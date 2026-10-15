"""Bounded private photo storage; API process never imports image decoders."""

import asyncio
import hashlib
import json
import os
import re
import signal
import stat
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from app.core.config import get_settings
from app.models.storage import asset_path
from app.sitetwin.schemas import PhotoRead

MAX_SOURCE_BYTES = 5 * 1024 * 1024
MAX_PREVIEW_BYTES = 32 * 1024 * 1024
WALL_SECONDS = 15
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ERRORS = {
    "sandbox_unavailable": (503, "The required Linux photograph sandbox is unavailable"),
    "source_integrity": (409, "Photograph integrity check failed"),
    "image_dimensions": (
        422,
        "Photographs must be at most 4096 pixels per side and 12 million pixels",
    ),
    "animated_image": (415, "Animated or multi-frame photographs are unsupported"),
    "invalid_image": (422, "Photograph structure could not be safely decoded"),
}


def safe_filename(value):
    name = re.split(r"[/\\]", value or "photograph")[-1]
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:200].strip(" .") or "photograph"


def checked_open(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    handle = os.fdopen(descriptor, "rb")
    info = os.fstat(handle.fileno())
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
        handle.close()
        raise ValueError("Unsafe photograph output")
    return handle


async def stage_source(upload, target):
    if upload.content_type not in {"image/jpeg", "image/png"}:
        raise HTTPException(415, "Only JPEG and PNG photographs are supported")
    size, checksum = 0, hashlib.sha256()
    with target.open("xb") as handle:
        while chunk := await upload.read(65536):
            size += len(chunk)
            if size > min(MAX_SOURCE_BYTES, get_settings().max_upload_bytes):
                raise HTTPException(413, "Photograph exceeds the configured limit (at most 5 MiB)")
            checksum.update(chunk)
            handle.write(chunk)
        handle.flush()
        os.fsync(handle.fileno())
    if not size:
        raise HTTPException(422, "Photograph is empty")
    return size, checksum.hexdigest()


def validate_preview(path, width, height):
    """Validate a metadata-free RGB(A) PNG envelope without decoding any pixels."""
    with checked_open(path, MAX_PREVIEW_BYTES) as handle:
        size = os.fstat(handle.fileno()).st_size
        if handle.read(8) != PNG_SIGNATURE:
            raise ValueError("Invalid canonical PNG")
        first, seen_data, ended = True, False, False
        while not ended:
            header = handle.read(8)
            if len(header) != 8:
                raise ValueError("Incomplete PNG")
            length, kind = struct.unpack(">I4s", header)
            if length > 1024 * 1024:
                raise ValueError("Oversized PNG chunk")
            data, checksum = handle.read(length), handle.read(4)
            if len(data) != length or len(checksum) != 4:
                raise ValueError("Incomplete PNG chunk")
            if zlib.crc32(data, zlib.crc32(kind)) & 0xFFFFFFFF != struct.unpack(">I", checksum)[0]:
                raise ValueError("Invalid PNG checksum")
            if first:
                if kind != b"IHDR" or length != 13:
                    raise ValueError("Invalid PNG header")
                w, h, depth, color, compression, filtering, interlace = struct.unpack(
                    ">IIBBBBB", data
                )
                if (w, h) != (width, height) or (
                    depth,
                    color,
                    compression,
                    filtering,
                    interlace,
                ) not in {(8, 2, 0, 0, 0), (8, 6, 0, 0, 0)}:
                    raise ValueError("Invalid canonical PNG pixels")
                first = False
            elif kind == b"IDAT":
                seen_data = True
            elif kind == b"IEND" and not length and seen_data:
                ended = True
            else:
                raise ValueError("Metadata or unsupported PNG chunk")
        if handle.read(1):
            raise ValueError("Trailing canonical PNG content")
        handle.seek(0)
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return size, digest


async def decode_isolated(source, source_hash, preview):
    if sys.platform != "linux":
        raise HTTPException(*ERRORS["sandbox_unavailable"])
    output = source.parent / "result.json"
    environment = {
        "PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin",
        "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": str(source.parent),
        "TMPDIR": str(source.parent),
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.sitetwin.image_worker",
        str(source),
        str(preview),
        str(output),
        source_hash,
        cwd=source.parent,
        env=environment,
        close_fds=True,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        returncode = await asyncio.wait_for(process.wait(), timeout=WALL_SECONDS)
    except BaseException as exc:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()
        if isinstance(exc, TimeoutError):
            raise HTTPException(422, "Photograph decoding exceeded the 15-second limit") from exc
        raise
    if returncode in {-signal.SIGXCPU, -signal.SIGXFSZ, -signal.SIGKILL}:
        raise HTTPException(422, "Photograph decoding exceeded its resource limit")
    try:
        with checked_open(output, 4096) as handle:
            result = json.load(handle)
        if not isinstance(result, dict):
            raise ValueError("Invalid decoder output")
        if "error_code" in result:
            raise HTTPException(*ERRORS.get(result["error_code"], ERRORS["invalid_image"]))
        if returncode or result.get("source_hash") != source_hash:
            raise ValueError("Decoder failed or input hash changed")
        if set(result) != {
            "source_hash",
            "source_media_type",
            "width",
            "height",
            "orientation_applied",
        }:
            raise ValueError("Unexpected decoder fields")
        return result
    except (OSError, ValueError, TypeError) as exc:
        raise HTTPException(422, "Photograph decoder returned invalid evidence") from exc


def publish_file(source, expected_hash, expected_size):
    key = uuid4()
    destination = asset_path(str(key))
    checksum, size = hashlib.sha256(), 0
    try:
        with checked_open(source, expected_size) as origin, destination.open("xb") as target:
            os.chmod(destination, 0o600)
            while chunk := origin.read(65536):
                size += len(chunk)
                if size > expected_size:
                    raise ValueError("File size changed")
                checksum.update(chunk)
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        if size != expected_size or checksum.hexdigest() != expected_hash:
            raise ValueError("File hash changed")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return key


def photo_evidence(upload, source_size, source_hash, decoded, preview):
    if decoded["source_media_type"] != upload.content_type:
        raise HTTPException(
            415, "Declared photograph media type does not match its decoded content"
        )
    try:
        preview_size, preview_hash = validate_preview(preview, decoded["width"], decoded["height"])
        return PhotoRead(
            source_filename=safe_filename(upload.filename),
            source_size_bytes=source_size,
            preview_size_bytes=preview_size,
            preview_hash=preview_hash,
            **decoded,
        )
    except ValueError as exc:
        raise HTTPException(422, "Photograph preview failed canonical validation") from exc
