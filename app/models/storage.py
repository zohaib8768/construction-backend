import hashlib
import os
import stat
import tempfile
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile

from app.core.config import get_settings


def media_root() -> Path:
    root = get_settings().media_root
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def asset_path(key: str) -> Path:
    # Keys are generated internally and contain no user filename or path component.
    if str(UUID(key)) != key:
        raise ValueError("Invalid storage key")
    return media_root() / key


async def save_note(upload: UploadFile) -> tuple[str, int, str]:
    # P00 accepts UTF-8 text notes only. IFC/PDF handling is deferred to P05.
    if upload.content_type != "text/plain":
        raise HTTPException(415, "P00 supports UTF-8 text/plain notes only")
    key, size, checksum = str(uuid4()), 0, hashlib.sha256()
    fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=media_root())
    try:
        import codecs

        decoder = codecs.getincrementaldecoder("utf-8")()
        with os.fdopen(fd, "wb") as target:
            while chunk := await upload.read(65536):
                size += len(chunk)
                if size > get_settings().max_upload_bytes:
                    raise HTTPException(413, "File exceeds configured size limit")
                decoder.decode(chunk)
                if b"\x00" in chunk:
                    raise HTTPException(415, "Binary content is not a text note")
                checksum.update(chunk)
                target.write(chunk)
            decoder.decode(b"", final=True)
            target.flush()
            os.fsync(target.fileno())
        if size == 0:
            raise HTTPException(422, "File is empty")
        os.replace(temporary, asset_path(key))
    except UnicodeDecodeError as exc:
        raise HTTPException(415, "File must contain valid UTF-8 text") from exc
    finally:
        Path(temporary).unlink(missing_ok=True)
        await upload.close()
    return key, size, checksum.hexdigest()


def open_asset(key: str, expected_hash: str, expected_size: int):
    # Verify and stream one handle: never reopen a checked path, follow a link,
    # or block on a substituted FIFO/device before checking its file type.
    try:
        fd = os.open(asset_path(key), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        handle = os.fdopen(fd, "rb")
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "File unavailable") from exc
    try:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise HTTPException(404, "File unavailable")
        if metadata.st_size != expected_size:
            raise HTTPException(409, "File integrity check failed")
        checksum, size = hashlib.sha256(), 0
        while chunk := handle.read(65536):
            size += len(chunk)
            if size > expected_size:
                raise HTTPException(409, "File integrity check failed")
            checksum.update(chunk)
        if size != expected_size or checksum.hexdigest() != expected_hash:
            raise HTTPException(409, "File integrity check failed")
        handle.seek(0)
    except Exception:
        handle.close()
        raise
    return handle


def file_chunks(handle) -> Iterator[bytes]:
    with handle:
        while chunk := handle.read(65536):
            yield chunk
