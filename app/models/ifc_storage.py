import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile

from app.core.config import get_settings
from app.models.storage import asset_path, media_root


def safe_filename(value: str | None) -> str:
    return re.sub(r"[^a-zA-Z0-9._ -]", "_", (value or "model.ifc"))[:200]


async def save_ifc(upload: UploadFile) -> tuple[str, int, str, str]:
    if not (upload.filename or "").lower().endswith(".ifc") or upload.content_type not in {
        "application/x-step",
        "application/step",
        "application/octet-stream",
        "application/x-ifc",
        "model/ifc",
        "text/plain",
    }:
        await upload.close()
        raise HTTPException(415, "Upload a plain IFC STEP .ifc file; ZIP and XML are unsupported")
    key, size, checksum = str(uuid4()), 0, hashlib.sha256()
    fd, temporary = tempfile.mkstemp(prefix=".ifc-upload-", dir=media_root())
    head, tail = b"", b""
    try:
        with os.fdopen(fd, "wb") as target:
            while chunk := await upload.read(65536):
                size += len(chunk)
                if size > min(get_settings().max_upload_bytes, 10 * 1024 * 1024):
                    raise HTTPException(413, "IFC exceeds configured size limit (maximum 10 MiB)")
                if b"\x00" in chunk:
                    raise HTTPException(415, "Upload a plain IFC STEP file")
                head = (head + chunk)[:65536]
                tail = (tail + chunk)[-256:]
                checksum.update(chunk)
                target.write(chunk)
            if not size:
                raise HTTPException(422, "IFC file is empty")
            if not head.lstrip().startswith(b"ISO-10303-21;") or not tail.rstrip().endswith(
                b"END-ISO-10303-21;"
            ):
                raise HTTPException(415, "File does not have a plain IFC STEP signature")
            if not re.search(rb"FILE_SCHEMA\s*\(\s*\(\s*'IFC4'\s*\)\s*\)\s*;", head, re.IGNORECASE):
                raise HTTPException(422, "unsupported: only IFC4 is supported")
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, asset_path(key))
    finally:
        Path(temporary).unlink(missing_ok=True)
        await upload.close()
    return key, size, checksum.hexdigest(), safe_filename(upload.filename)


def save_viewer(viewer: dict) -> tuple[str, str]:
    raw = json.dumps(viewer, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("Viewer artifact exceeds 32 MiB")
    key = str(uuid4())
    fd, temporary = tempfile.mkstemp(prefix=".ifc-viewer-", dir=media_root())
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(raw)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, asset_path(key))
    finally:
        Path(temporary).unlink(missing_ok=True)
    return key, hashlib.sha256(raw).hexdigest()
