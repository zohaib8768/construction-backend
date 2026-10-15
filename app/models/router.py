import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from starlette.responses import StreamingResponse

from app.accounts.security import Auth
from app.audit.service import record
from app.core.db import DB
from app.models.models import Asset
from app.models.storage import asset_path, file_chunks, open_asset, save_note
from app.projects.access import project_access

router = APIRouter(prefix="/projects/{project_id}/assets", tags=["private files"])


class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    filename: str
    sha256: str
    size: int
    content_type: str
    scan_status: str
    created_at: datetime


@router.get("/", response_model=list[AssetRead])
async def list_assets(project_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return (
        await db.scalars(
            select(Asset)
            .where(
                Asset.project_id == project_id,
                Asset.content_type == "text/plain",
                Asset.scan_status == "validated_text",
            )
            .order_by(Asset.created_at.desc())
        )
    ).all()


@router.post("/", response_model=AssetRead, status_code=201)
async def upload_note(project_id: UUID, auth: Auth, db: DB, file: Annotated[UploadFile, File()]):
    await project_access(db, auth, project_id, "write")
    key, size, checksum = await save_note(file)
    filename = re.sub(r"[^a-zA-Z0-9._ -]", "_", (file.filename or "note.txt"))[:200]
    asset = Asset(
        project_id=project_id,
        object_key=key,
        filename=filename,
        size=size,
        sha256=checksum,
        content_type="text/plain",
        scan_status="validated_text",
    )
    try:
        db.add(asset)
        await db.flush()
        record(db, auth, "asset.created", asset.id, project_id, {"sha256": checksum})
        await db.commit()
    except Exception:
        await db.rollback()
        asset_path(key).unlink(missing_ok=True)
        raise
    return asset


@router.get("/{asset_id}/download")
async def download_asset(project_id: UUID, asset_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    asset = await db.scalar(
        select(Asset).where(
            Asset.id == asset_id,
            Asset.project_id == project_id,
            Asset.content_type == "text/plain",
            Asset.scan_status == "validated_text",
        )
    )
    if not asset:
        raise HTTPException(404, "File not found")
    handle = open_asset(asset.object_key, asset.sha256, asset.size)
    return StreamingResponse(
        file_chunks(handle),
        media_type="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="{asset.filename}"',
            "Content-Length": str(asset.size),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
