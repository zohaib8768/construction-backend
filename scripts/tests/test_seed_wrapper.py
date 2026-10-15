"""The local Docker wrapper preserves host identity and private receipt permissions."""

import os
import subprocess
from pathlib import Path


def test_docker_wrapper_uses_host_identity_private_receipts_and_readonly_fixtures(
    tmp_path,
):
    wrapper = Path(__file__).parents[1] / "seed-demo.sh"
    assert wrapper.is_file()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_docker = fake_bin / "docker"
    fake_docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$DEMO_ARGV_FILE"\n')
    fake_docker.chmod(0o700)
    argv_file = tmp_path / "argv"
    receipts = tmp_path / "receipts"
    env = {
        **os.environ,
        "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
        "DEMO_RECEIPT_DIR": str(receipts),
        "DEMO_ARGV_FILE": str(argv_file),
        "DEMO_PASSWORD": "explicit-test-password-not-an-argument",
    }
    result = subprocess.run(
        [str(wrapper), "--email", "synthetic@example.com"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    args = argv_file.read_text().splitlines()
    assert args[:4] == ["compose", "run", "--rm", "--no-deps"]
    assert args[args.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"
    assert (
        "DEMO_PASSWORD" in args
        and env["DEMO_PASSWORD"] not in argv_file.read_text() + result.stdout
    )
    assert any(arg.endswith("/fixtures:/fixtures:ro") for arg in args)
    assert str(receipts) + ":/receipts" in args
    assert receipts.stat().st_mode & 0o777 == 0o700
    assert args[-5:] == [
        "api",
        "python",
        "scripts/seed_demo.py",
        "--email",
        "synthetic@example.com",
    ]
