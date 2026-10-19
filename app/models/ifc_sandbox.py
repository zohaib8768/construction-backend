"""Fail-closed Linux process isolation for the untrusted native IFC parser."""

import ctypes
import ctypes.util
import errno
import hashlib
import json
import math
import os
import platform
import resource
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_SOURCE_BYTES = 100 * 1024 * 1024  # Absolute bound of the upload configuration.
MAX_OUTPUT_BYTES = 32 * 1024 * 1024
CPU_SECONDS = 90
WALL_SECONDS = 120
ADDRESS_SPACE_BYTES = 2 * 1024 * 1024 * 1024

ERROR_MESSAGES = {
    "invalid_source": "IFC source file is unavailable or unsafe",
    "source_integrity": "IFC source checksum does not match the saved upload",
    "sandbox_unavailable": "The required Linux IFC sandbox is unavailable",
    "parser_timeout": "IFC import exceeded the configured wall-clock limit",
    "resource_limit": "IFC import exceeded the configured resource limits",
    "parser_failure": "IFC import failed in the isolated parser",
    "invalid_output": "IFC parser output is invalid or exceeds its limit",
    "invalid_ifc": "IFC structure could not be parsed",
    "unsupported_schema": "Only IFC4 STEP files are supported",
}


class SandboxError(Exception):
    def __init__(self, code: str):
        self.code = code if code in ERROR_MESSAGES else "parser_failure"
        self.message = ERROR_MESSAGES[self.code]
        super().__init__(self.message)


class _Ruleset(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


class _PathRule(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


class _ArgumentComparison(ctypes.Structure):
    _fields_ = [
        ("arg", ctypes.c_uint),
        ("op", ctypes.c_int),
        ("datum_a", ctypes.c_uint64),
        ("datum_b", ctypes.c_uint64),
    ]


def _filesystem_policy(libc, source: Path, outputdir: Path):
    # These syscall numbers are shared by the supported Linux 64-bit ABIs.
    abi = libc.syscall(444, None, 0, 1)
    if abi < 3:
        raise SandboxError("sandbox_unavailable")
    handled = (1 << 15) - 1  # All filesystem operations through ABI3/TRUNCATE.
    if abi >= 5:
        handled |= 1 << 15  # Also deny device ioctl access unless explicitly granted.
    attributes = _Ruleset(handled)
    ruleset = libc.syscall(444, ctypes.byref(attributes), ctypes.sizeof(attributes), 0)
    if ruleset < 0:
        raise SandboxError("sandbox_unavailable")
    read = (1 << 0) | (1 << 2) | (1 << 3)
    private_write = read & ~(1 << 0)
    private_write |= sum(1 << bit for bit in (1, 4, 5, 7, 8, 13, 14))
    paths = {
        Path(__file__).resolve().parents[1]: read,
        Path(sys.prefix).resolve(): read,
        Path(sys.base_prefix).resolve(): read,
        Path("/usr/lib"): read,
        Path("/lib"): read,
        Path("/lib64"): read,
        Path("/etc/ld.so.cache"): 1 << 2,
        Path("/etc/localtime"): 1 << 2,
        source: 1 << 2,
        outputdir: private_write,
    }
    try:
        for path, access in paths.items():
            if not path.exists():
                continue
            path = path.resolve(strict=True)
            descriptor = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
            try:
                rule = _PathRule(access & handled, descriptor)
                if libc.syscall(445, ruleset, 1, ctypes.byref(rule), 0) < 0:
                    raise SandboxError("sandbox_unavailable")
            finally:
                os.close(descriptor)
        if libc.syscall(446, ruleset, 0) < 0:
            raise SandboxError("sandbox_unavailable")
    finally:
        os.close(ruleset)


def _syscall_policy():
    library = ctypes.util.find_library("seccomp")
    if not library:
        raise SandboxError("sandbox_unavailable")
    seccomp = ctypes.CDLL(library, use_errno=True)
    seccomp.seccomp_init.argtypes = [ctypes.c_uint32]
    seccomp.seccomp_init.restype = ctypes.c_void_p
    seccomp.seccomp_release.argtypes = [ctypes.c_void_p]
    seccomp.seccomp_load.argtypes = [ctypes.c_void_p]
    seccomp.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    seccomp.seccomp_rule_add.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    seccomp.seccomp_rule_add_array.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.POINTER(_ArgumentComparison),
    ]
    context = seccomp.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW; native ABI only.
    if not context:
        raise SandboxError("sandbox_unavailable")
    denied = 0x00050000 | errno.EPERM  # SCMP_ACT_ERRNO(EPERM).
    try:
        for name in (
            "socket",
            "socketpair",
            "connect",
            "bind",
            "listen",
            "accept",
            "accept4",
            "sendto",
            "sendmsg",
            "sendmmsg",
            "execve",
            "execveat",
            "fork",
            "vfork",
            "clone3",
            "ptrace",
            "process_vm_readv",
            "process_vm_writev",
            "kill",
            "io_uring_setup",
            "io_uring_enter",
            "io_uring_register",
        ):
            number = seccomp.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and seccomp.seccomp_rule_add(context, denied, number, 0) < 0:
                raise SandboxError("sandbox_unavailable")
        # Allow native helper threads, but forbid clone without CLONE_THREAD.
        clone = seccomp.seccomp_syscall_resolve_name(b"clone")
        comparison = _ArgumentComparison(0, 7, 0x10000, 0)  # SCMP_CMP_MASKED_EQ.
        if (
            clone < 0
            or seccomp.seccomp_rule_add_array(context, denied, clone, 1, ctypes.byref(comparison))
            < 0
        ):
            raise SandboxError("sandbox_unavailable")
        if seccomp.seccomp_load(context) < 0:
            raise SandboxError("sandbox_unavailable")
    finally:
        seccomp.seccomp_release(context)


def restrict_process(source: Path, outputdir: Path):
    """Called by the trusted CLI after native preload and before opening the IFC."""
    if sys.platform != "linux" or platform.machine() not in {"aarch64", "x86_64"}:
        raise SandboxError("sandbox_unavailable")
    source, outputdir = source.resolve(strict=True), outputdir.resolve(strict=True)
    if source.parent != outputdir:
        raise SandboxError("invalid_source")
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS + 1))
        resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        libc.prctl.argtypes = [
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        if libc.prctl(38, 1, 0, 0, 0) < 0:  # PR_SET_NO_NEW_PRIVS.
            raise SandboxError("sandbox_unavailable")
        _syscall_policy()
        _filesystem_policy(libc, source, outputdir)
    except SandboxError:
        raise
    except (OSError, ValueError) as exc:
        raise SandboxError("sandbox_unavailable") from exc


def _copy_source(source: Path, destination: Path, expected_hash: str):
    checksum, size = hashlib.sha256(), 0
    try:
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as origin:
            if not stat.S_ISREG(os.fstat(origin.fileno()).st_mode):
                raise SandboxError("invalid_source")
            with destination.open("xb") as target:
                while chunk := origin.read(65536):
                    size += len(chunk)
                    if size > MAX_SOURCE_BYTES:
                        raise SandboxError("resource_limit")
                    checksum.update(chunk)
                    target.write(chunk)
    except OSError as exc:
        raise SandboxError("invalid_source") from exc
    if not size or checksum.hexdigest() != expected_hash:
        raise SandboxError("source_integrity")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nonfinite JSON number")
    return number


def _reject_constant(value):
    raise ValueError(f"Nonfinite JSON constant: {value}")


def _read_output(path: Path):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_OUTPUT_BYTES:
                raise SandboxError("invalid_output")
            raw = handle.read(MAX_OUTPUT_BYTES + 1)
        if len(raw) > MAX_OUTPUT_BYTES:
            raise SandboxError("invalid_output")
        result = json.loads(raw, parse_float=_finite_float, parse_constant=_reject_constant)
        if not isinstance(result, dict):
            raise SandboxError("invalid_output")
        return result
    except (OSError, ValueError, RecursionError) as exc:
        raise SandboxError("invalid_output") from exc


def _run_isolated(source_path: Path, expected_sha256: str, operation: dict | None) -> dict:
    """Copy/revalidate privately, parse without credentials, return bounded JSON."""
    if sys.platform != "linux":
        raise SandboxError("sandbox_unavailable")
    with tempfile.TemporaryDirectory(prefix="ifc-parse-") as temporary:
        directory = Path(temporary)
        source, output = directory / "source.ifc", directory / "result.json"
        _copy_source(Path(source_path), source, expected_sha256)
        environment = {
            "PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin",
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "HOME": temporary,
            "TMPDIR": temporary,
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
        }
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "app.models.ifc_editor" if operation is not None else "app.models.ifc_parser",
                str(source),
                str(output),
                *([json.dumps(operation, allow_nan=False)] if operation is not None else []),
            ],
            cwd=temporary,
            env=environment,
            close_fds=True,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            returncode = process.wait(timeout=WALL_SECONDS)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
            raise SandboxError("parser_timeout") from exc
        except BaseException:
            # Cancellation or a Celery soft timeout must not orphan the native child.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
            raise
        if returncode in {-signal.SIGXCPU, -signal.SIGXFSZ, -signal.SIGKILL}:
            raise SandboxError("resource_limit")
        if returncode and not output.exists():
            raise SandboxError("parser_failure")
        result = _read_output(output)
        if "error_code" in result:
            raise SandboxError(result["error_code"])
        if returncode:
            raise SandboxError("parser_failure")
        if result.get("source_hash") != expected_sha256:
            raise SandboxError("source_integrity")
        return result


def parse_isolated(source_path: Path, expected_sha256: str) -> dict:
    return _run_isolated(source_path, expected_sha256, None)


def edit_isolated(source_path: Path, expected_sha256: str, express_id: int, translation_m) -> dict:
    return _run_isolated(
        source_path,
        expected_sha256,
        {"express_id": express_id, "translation_m": list(translation_m)},
    )
