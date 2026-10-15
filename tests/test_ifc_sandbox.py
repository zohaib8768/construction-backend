"""Pure filesystem/process tests; no database or broker is touched."""

import hashlib
import json
import os
import subprocess
import sys

import pytest

from app.models.ifc_sandbox import MAX_OUTPUT_BYTES, SandboxError, _copy_source, _read_output


def test_source_copy_rechecks_hash_and_rejects_symlinks(tmp_path):
    raw = b"ISO-10303-21;\nEND-ISO-10303-21;"
    source = tmp_path / "source.ifc"
    source.write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    target = tmp_path / "copy.ifc"
    _copy_source(source, target, checksum)
    assert target.read_bytes() == raw
    with pytest.raises(SandboxError, match="checksum"):
        _copy_source(source, tmp_path / "wrong.ifc", "0" * 64)
    link = tmp_path / "link.ifc"
    link.symlink_to(source)
    with pytest.raises(SandboxError) as failure:
        _copy_source(link, tmp_path / "linked.ifc", checksum)
    assert failure.value.code == "invalid_source"


@pytest.mark.parametrize(
    "raw", ['{"value":NaN}', '{"value":Infinity}', '{"value":1e10000}', "[]", "{"]
)
def test_parser_output_rejects_nonfinite_or_invalid_json(tmp_path, raw):
    output = tmp_path / "result.json"
    output.write_text(raw)
    with pytest.raises(SandboxError) as failure:
        _read_output(output)
    assert failure.value.code == "invalid_output"


def test_valid_json_preserves_null_and_source_precision_and_blocks_output_symlink(tmp_path):
    output = tmp_path / "result.json"
    data = {"quantity": "123456789.000000001", "missing": None, "positions": [1.2, 0, -3]}
    output.write_text(json.dumps(data))
    assert _read_output(output) == data
    link = tmp_path / "linked.json"
    link.symlink_to(output)
    with pytest.raises(SandboxError) as failure:
        _read_output(link)
    assert failure.value.code == "invalid_output"


def test_fifo_source_and_output_do_not_block(tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(SandboxError) as source_failure:
        _copy_source(fifo, tmp_path / "copy.ifc", "0" * 64)
    assert source_failure.value.code == "invalid_source"
    with pytest.raises(SandboxError) as output_failure:
        _read_output(fifo)
    assert output_failure.value.code == "invalid_output"


def test_unknown_error_cannot_expose_native_or_uploaded_text():
    failure = SandboxError("private uploaded metadata or native path")
    assert failure.code == "parser_failure"
    assert "private uploaded" not in str(failure)


def test_oversized_output_is_rejected_before_loading(tmp_path):
    output = tmp_path / "large.json"
    with output.open("wb") as handle:
        handle.truncate(MAX_OUTPUT_BYTES + 1)
    with pytest.raises(SandboxError) as failure:
        _read_output(output)
    assert failure.value.code == "invalid_output"


def test_runner_scrubs_credentials_revalidates_private_copy_and_closes_fds(tmp_path, monkeypatch):
    from app.models import ifc_sandbox

    source = tmp_path / "source.ifc"
    raw = b"ISO-10303-21;"
    source.write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    monkeypatch.setenv("APP_SECRET_KEY", "synthetic secret must not enter child")
    monkeypatch.setenv("DATABASE_URL", "synthetic database credential")
    monkeypatch.setenv("REDIS_URL", "synthetic broker credential")
    monkeypatch.setattr(sys, "platform", "linux")

    def launch(command, **settings):
        assert not {"APP_SECRET_KEY", "DATABASE_URL", "REDIS_URL"} & settings["env"].keys()
        assert settings["close_fds"] and settings["start_new_session"]
        copied, output = map(ifc_sandbox.Path, command[-2:])
        assert copied.parent == output.parent and copied != source
        assert copied.read_bytes() == raw
        assert settings["cwd"] == str(copied.parent)
        output.write_text(json.dumps({"source_hash": checksum}))

        class Completed:
            def wait(self, timeout):
                assert timeout == ifc_sandbox.WALL_SECONDS
                return 0

        return Completed()

    monkeypatch.setattr(subprocess, "Popen", launch)
    assert ifc_sandbox.parse_isolated(source, checksum) == {"source_hash": checksum}


@pytest.mark.skipif(
    sys.platform != "linux", reason="Fail-closed parser sandbox runs in Linux Docker"
)
def test_linux_child_blocks_network_filesystem_processes_and_applies_limits(tmp_path):
    source = tmp_path / "source.ifc"
    source.write_text("ISO-10303-21;")
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.write_text("Synthetic forbidden-file probe")
    script = """
import json, os, resource, socket, subprocess, sys
from pathlib import Path
from app.models.ifc_sandbox import ADDRESS_SPACE_BYTES, CPU_SECONDS, MAX_OUTPUT_BYTES, restrict_process
source, outside = Path(sys.argv[1]), Path(sys.argv[2])
restrict_process(source, source.parent)
for action in [lambda: socket.socket(), lambda: outside.read_bytes(),
               lambda: Path('/proc/self/environ').read_bytes(),
               lambda: subprocess.run(['/bin/true'],check=True)]:
    try: action()
    except PermissionError: pass
    else: raise AssertionError('Sandbox escape allowed')
assert resource.getrlimit(resource.RLIMIT_CORE)==(0,0)
assert resource.getrlimit(resource.RLIMIT_AS)==(ADDRESS_SPACE_BYTES,ADDRESS_SPACE_BYTES)
assert resource.getrlimit(resource.RLIMIT_CPU)==(CPU_SECONDS,CPU_SECONDS+1)
assert resource.getrlimit(resource.RLIMIT_FSIZE)==(MAX_OUTPUT_BYTES,MAX_OUTPUT_BYTES)
assert source.read_text()=='ISO-10303-21;'
(source.parent/'result.json').write_text('{}')
print('isolation and resource limits passed')
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(source), str(outside)],
        env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert "isolation and resource limits passed" in result.stdout
