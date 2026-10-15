"""Run the actual backup shell script against a stateful fake Docker CLI."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "backup.sh"
FAKE_DOCKER = r"""#!/usr/bin/env python3
import gzip
import io
import json
import os
import signal
import sys
import tarfile
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
assert args[0] == "compose", args
action = args[1]
failure = os.environ.get("FAKE_FAILURE", "")
if action == "ps":
    assert args[2:] == ["--status", "running", "--services"]
    if failure == "ps": sys.exit(11)
    print(os.environ.get("FAKE_RUNNING", "api\nworker\nweb\npostgres\nredis"))
elif action == "stop":
    if failure == "stop": sys.exit(12)
    if failure == "signal":
        os.kill(os.getppid(), signal.SIGTERM)
elif action == "start":
    if failure == "start": sys.exit(13)
elif action == "exec" and "pg_restore" in args:
    dump = sys.stdin.buffer.read()
    if args[-1] == "--list":
        assert args[-2:] == ["pg_restore", "--list"]
        if failure == "validate_dump" or dump != b"PGDMP-synthetic-private-dump\n": sys.exit(14)
        print("; synthetic PostgreSQL TOC listing")
    else:
        assert args[-3:] == ["pg_restore", "--exit-on-error", "--file=/dev/null"]
        if failure == "validate_dump_data" or dump != b"PGDMP-synthetic-private-dump\n": sys.exit(17)
elif action == "exec":
    assert args[2:6] == ["-T", "postgres", "sh", "-c"]
    assert "pg_dump" in args[-1] and "-Fc" in args[-1]
    if failure == "dump":
        sys.stdout.buffer.write(b"partial dump")
        sys.exit(15)
    if failure != "empty_dump": sys.stdout.buffer.write(b"PGDMP-synthetic-private-dump\n")
elif action == "run":
    assert args[2:] == ["--rm", "-T", "--no-deps", "api", "tar", "-czf", "-", "-C", "/app/data", "media"]
    destination = Path(os.environ["FAKE_DESTINATION"])
    if os.environ.get("FAKE_RACE"):
        destination.mkdir(exist_ok=True)
        (destination / "database.dump").write_bytes(b"previous valid database")
        (destination / "media.tar.gz").write_bytes(b"previous valid media")
        (destination / "SHA256SUMS").write_bytes(b"previous valid manifest")
    else:
        assert not destination.exists() or not any(destination.iterdir()), "partial backup published"
    if failure == "archive":
        sys.stdout.buffer.write(b"partial archive")
        sys.exit(16)
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        if failure != "empty_archive":
            directory = tarfile.TarInfo("media")
            directory.type = tarfile.DIRTYPE
            archive.addfile(directory)
            member = tarfile.TarInfo("../escape" if failure == "traversal" else "media/private.bin")
            content = b"synthetic private media"
            member.size = len(content)
            if failure == "symlink":
                member.type = tarfile.SYMTYPE
                member.linkname = "/etc/passwd"
                member.size = 0
            archive.addfile(member, io.BytesIO(content) if member.isfile() else None)
    data = output.getvalue()
    if failure == "corrupt_archive": data = b"not a gzip archive"
    if failure == "truncated_archive": data = data[:-8]
    sys.stdout.buffer.write(data)
else:
    raise AssertionError(args)
"""


def run_backup(tmp_path, *, failure="", running=None, existing=None, race=False):
    tools = tmp_path / "tools"
    tools.mkdir()
    executable = tools / "docker"
    executable.write_text(FAKE_DOCKER)
    executable.chmod(0o755)
    destination = tmp_path / "private backups" / "paired snapshot"
    if existing == "empty":
        destination.mkdir(parents=True)
    elif existing == "file":
        destination.parent.mkdir()
        destination.write_bytes(b"do not overwrite")
    elif existing == "hidden":
        destination.mkdir(parents=True)
        (destination / ".keep").write_bytes(b"do not overwrite")
    elif existing == "valid":
        destination.mkdir(parents=True)
        for name in ("database.dump", "media.tar.gz", "SHA256SUMS"):
            (destination / name).write_bytes(b"previous " + name.encode())
    elif existing == "symlink":
        target = tmp_path / "unrelated"
        target.mkdir()
        destination.parent.mkdir()
        destination.symlink_to(target, target_is_directory=True)
    log = tmp_path / "docker.jsonl"
    environment = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"])
    environment.update(
        FAKE_LOG=str(log),
        FAKE_FAILURE=failure,
        FAKE_DESTINATION=str(destination),
    )
    if running is not None:
        environment["FAKE_RUNNING"] = "\n".join(running)
    if race:
        environment["FAKE_RACE"] = "1"
    result = subprocess.run(
        ["sh", str(SCRIPT), str(destination)],
        env=environment,
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    calls = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )
    assert not list(destination.parent.glob(".backup-stage-*")), result.stderr
    return result, destination, calls


@pytest.mark.parametrize("existing", [None, "empty"])
def test_validated_private_pair_and_manifest_are_published_together(tmp_path, existing):
    result, destination, calls = run_backup(tmp_path, existing=existing)
    assert result.returncode == 0, result.stderr
    assert {path.name for path in destination.iterdir()} == {
        "database.dump",
        "media.tar.gz",
        "SHA256SUMS",
    }
    assert destination.stat().st_mode & 0o777 == 0o700
    for path in destination.iterdir():
        assert path.stat().st_mode & 0o777 == 0o600
    for line in (destination / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ")
        assert digest == hashlib.sha256((destination / name).read_bytes()).hexdigest()
    assert [call[1] for call in calls] == [
        "ps",
        "stop",
        "exec",
        "run",
        "exec",
        "exec",
        "start",
    ]
    assert calls[1][2:] == calls[-1][2:] == ["api", "worker"]


@pytest.mark.parametrize("existing", ["file", "hidden", "valid", "symlink"])
def test_existing_backup_or_symlink_is_never_touched_or_stops_services(
    tmp_path, existing
):
    result, destination, calls = run_backup(tmp_path, existing=existing)
    assert result.returncode != 0
    assert calls == []
    if existing == "valid":
        for path in destination.iterdir():
            assert path.read_bytes() == b"previous " + path.name.encode()
    elif existing == "hidden":
        assert (destination / ".keep").read_bytes() == b"do not overwrite"
    elif existing == "file":
        assert destination.read_bytes() == b"do not overwrite"
    else:
        assert destination.is_symlink()
        assert list(destination.iterdir()) == []


@pytest.mark.parametrize(
    "failure",
    [
        "stop",
        "dump",
        "empty_dump",
        "archive",
        "validate_dump",
        "validate_dump_data",
        "corrupt_archive",
        "truncated_archive",
        "empty_archive",
        "traversal",
        "symlink",
        "signal",
    ],
)
def test_partial_or_invalid_pair_is_removed_and_prior_running_writers_recover(
    tmp_path, failure
):
    result, destination, calls = run_backup(
        tmp_path, failure=failure, running=["web", "postgres", "api"]
    )
    assert result.returncode != 0
    assert not destination.exists()
    assert calls[-1] == ["compose", "start", "api"]
    assert "worker" not in calls[-1]


def test_previously_stopped_services_are_not_started(tmp_path):
    result, destination, calls = run_backup(tmp_path, running=["postgres", "redis"])
    assert result.returncode == 0, result.stderr
    assert destination.is_dir()
    assert all(call[1] not in {"start", "stop"} for call in calls)


def test_state_probe_failure_does_not_attempt_dump_or_change_writer_state(tmp_path):
    result, destination, calls = run_backup(tmp_path, failure="ps")
    assert result.returncode != 0
    assert not destination.exists()
    assert calls == [["compose", "ps", "--status", "running", "--services"]]


def test_failed_writer_recovery_returns_error_but_retains_verified_backup(tmp_path):
    result, destination, calls = run_backup(tmp_path, failure="start")
    assert result.returncode != 0
    assert {path.name for path in destination.iterdir()} == {
        "database.dump",
        "media.tar.gz",
        "SHA256SUMS",
    }
    assert calls[-1][1] == "start"
    assert "recovery failed" in result.stderr


def test_concurrent_destination_creation_cannot_replace_another_complete_pair(tmp_path):
    result, destination, calls = run_backup(tmp_path, race=True)
    assert result.returncode != 0
    assert (destination / "database.dump").read_bytes() == b"previous valid database"
    assert (destination / "media.tar.gz").read_bytes() == b"previous valid media"
    assert (destination / "SHA256SUMS").read_bytes() == b"previous valid manifest"
    assert calls[-1][1] == "start"
