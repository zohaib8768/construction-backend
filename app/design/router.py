from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.accounts.security import Auth
from app.core.db import DB
from app.design.generator import generate
from app.design.schemas import ConceptInput, ConceptRead, DesignPreview, VersionList
from app.design.service import create_concept, find_version, read_concept
from app.models.models import ModelVersion
from app.projects.access import project_access

router = APIRouter(prefix="/projects/{project_id}", tags=["concept design"])


@router.post("/concept-models/preview/", response_model=DesignPreview)
async def preview_concept(project_id: UUID, payload: ConceptInput, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    if payload.parent_version_id is not None:
        parent = await find_version(db, project_id, payload.parent_version_id)
        if parent.source_type != "concept":
            raise HTTPException(422, "unsupported: concept revisions require a concept parent")
    return generate(payload)


@router.post("/concept-models/", response_model=ConceptRead, status_code=201)
async def save_concept(project_id: UUID, payload: ConceptInput, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    return await create_concept(db, auth, project_id, payload)


@router.get("/model-versions/", response_model=VersionList)
async def versions(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    query = select(ModelVersion).where(
        ModelVersion.project_id == project_id, ModelVersion.source_type == "concept"
    )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    items = (
        await db.scalars(query.order_by(ModelVersion.ordinal.desc()).offset(offset).limit(limit))
    ).all()
    return VersionList(items=items, total=total, offset=offset, limit=limit)


@router.get("/model-versions/{version_id}/", response_model=ConceptRead)
async def concept(project_id: UUID, version_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await read_concept(db, await find_version(db, project_id, version_id))
