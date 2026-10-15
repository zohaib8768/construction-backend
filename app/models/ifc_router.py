import hashlib
import os
import stat
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from starlette.responses import StreamingResponse

from app.accounts.security import Auth
from app.core.db import DB
from app.models.ifc_models import IfcImportJob
from app.models.ifc_schemas import (
    IfcJobList,
    IfcJobRead,
    IfcModelList,
    IfcModelRead,
    IfcUploadInput,
)
from app.models.ifc_service import (
    create_upload,
    find_ifc,
    find_job,
    read_ifc,
    read_ifc_summary,
    read_job,
    retry_job,
)
from app.models.models import Asset, ModelVersion
from app.models.storage import asset_path, file_chunks
from app.projects.access import project_access

router = APIRouter(prefix="/projects/{project_id}", tags=["IFC models"])


@router.post("/ifc-uploads/", response_model=IfcJobRead, status_code=202)
async def upload_ifc(
    project_id: UUID,
    auth: Auth,
    db: DB,
    file: Annotated[
        UploadFile, File(description="Plain IFC4 STEP .ifc file; configured size limit")
    ],
    metadata: Annotated[
        str, Form(description="JSON: name, source, is_demo_data, idempotency_key UUID")
    ],
):
    await project_access(db, auth, project_id, "write")
    try:
        payload = IfcUploadInput.model_validate_json(metadata)
    except ValidationError as exc:
        raise HTTPException(422, "Invalid IFC upload metadata") from exc
    return await create_upload(db, auth, project_id, payload, file)


@router.get("/ifc-jobs/", response_model=IfcJobList)
async def jobs(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    query = select(IfcImportJob).where(IfcImportJob.project_id == project_id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await db.scalars(
            query.order_by(IfcImportJob.created_at.desc(), IfcImportJob.id)
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return IfcJobList(
        items=[await read_job(db, job) for job in rows], total=total, offset=offset, limit=limit
    )


@router.get("/ifc-jobs/{job_id}/", response_model=IfcJobRead)
async def job(project_id: UUID, job_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await read_job(db, await find_job(db, project_id, job_id))


@router.post("/ifc-jobs/{job_id}/retry/", response_model=IfcJobRead, status_code=202)
async def retry(project_id: UUID, job_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    return await retry_job(db, auth, project_id, job_id)


def attachment(key: str, filename: str, media_type: str, expected_hash: str):
    try:
        descriptor = os.open(asset_path(key), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        handle = os.fdopen(descriptor, "rb")
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "IFC artifact unavailable") from exc
    try:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise HTTPException(404, "IFC artifact unavailable")
        checksum = hashlib.sha256()
        size = 0
        while chunk := handle.read(65536):
            size += len(chunk)
            if size > 32 * 1024 * 1024:
                raise HTTPException(409, "IFC artifact integrity check failed")
            checksum.update(chunk)
        if checksum.hexdigest() != expected_hash:
            raise HTTPException(409, "IFC artifact integrity check failed")
        handle.seek(0)
    except Exception:
        handle.close()
        raise
    return StreamingResponse(
        file_chunks(handle),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Length": str(size),
        },
    )


@router.get("/ifc-jobs/{job_id}/source/", response_class=StreamingResponse)
async def job_source(project_id: UUID, job_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    imported = await find_job(db, project_id, job_id)
    asset = await db.get(Asset, imported.asset_id)
    return attachment(
        asset.object_key, f"ifc-source-{job_id}.ifc", "application/x-step", asset.sha256
    )


@router.get("/ifc-models/", response_model=IfcModelList)
async def models(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    query = select(ModelVersion).where(
        ModelVersion.project_id == project_id, ModelVersion.source_type == "ifc"
    )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await db.scalars(query.order_by(ModelVersion.ordinal.desc()).offset(offset).limit(limit))
    ).all()
    return IfcModelList(
        items=[await read_ifc_summary(db, row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/ifc-models/{version_id}/", response_model=IfcModelRead)
async def model(project_id: UUID, version_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await read_ifc(db, await find_ifc(db, project_id, version_id))


@router.get("/ifc-models/{version_id}/source/", response_class=StreamingResponse)
async def model_source(project_id: UUID, version_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    version = await find_ifc(db, project_id, version_id)
    asset = await db.get(Asset, version.asset_id)
    return attachment(
        asset.object_key, f"ifc-source-{version_id}.ifc", "application/x-step", asset.sha256
    )


@router.get("/ifc-models/{version_id}/viewer-asset/", response_class=StreamingResponse)
async def viewer(project_id: UUID, version_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    await find_ifc(db, project_id, version_id)
    imported = await db.scalar(
        select(IfcImportJob).where(IfcImportJob.model_version_id == version_id)
    )
    return attachment(
        imported.viewer_key,
        f"ifc-viewer-{version_id}.json",
        "application/json",
        imported.viewer_hash,
    )
