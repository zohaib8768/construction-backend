from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from starlette.responses import StreamingResponse

from app.accounts.security import Auth
from app.core.db import DB
from app.models.storage import file_chunks, open_asset
from app.projects.access import project_access
from app.sitetwin.models import SiteObservation
from app.sitetwin.schemas import ObservationInput, ObservationList, ObservationRead
from app.sitetwin.schemas import SiteReviewInput as ReviewInput
from app.sitetwin.schemas import SiteReviewList as ReviewList
from app.sitetwin.schemas import SiteReviewRead as ReviewRead
from app.sitetwin.service import (
    create_observation,
    create_review,
    find_observation,
    read_observation,
    review_chain,
)

router = APIRouter(
    prefix="/projects/{project_id}/site-observations", tags=["SiteTwin observations"]
)


@router.post("/", response_model=ObservationRead, status_code=201)
async def save_observation(
    project_id: UUID,
    auth: Auth,
    db: DB,
    file: Annotated[UploadFile, File()],
    metadata: Annotated[str, Form()],
):
    try:
        await project_access(db, auth, project_id, "write")
        if len(metadata.encode("utf-8")) > 16 * 1024:
            raise HTTPException(422, "Observation metadata exceeds its supported limit")
        try:
            payload = ObservationInput.model_validate_json(metadata)
        except ValidationError as exc:
            raise HTTPException(
                422,
                "Provide an explicit timezone-aware ISO timestamp, single-line location, description and demo classification; unknown fields are unsupported",
            ) from exc
        return await create_observation(db, auth, project_id, payload, file)
    finally:
        await file.close()


@router.get("/", response_model=ObservationList)
async def observations(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    query = select(SiteObservation).where(SiteObservation.project_id == project_id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await db.scalars(query.order_by(SiteObservation.ordinal.desc()).offset(offset).limit(limit))
    ).all()
    items = []
    for row in rows:
        chain = await review_chain(db, project_id, row.id)
        items.append(read_observation(row, chain[-1] if chain else None))
    return ObservationList(items=items, total=total, offset=offset, limit=limit)


@router.get("/{observation_id}/", response_model=ObservationRead)
async def observation(project_id: UUID, observation_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    row = await find_observation(db, project_id, observation_id)
    chain = await review_chain(db, project_id, observation_id)
    return read_observation(row, chain[-1] if chain else None)


async def photo_response(db, project_id, observation_id, preview):
    row = await find_observation(db, project_id, observation_id)
    photo = read_observation(row).photo
    prefix = "preview" if preview else "source"
    size = getattr(photo, f"{prefix}_size_bytes")
    digest = getattr(photo, f"{prefix}_hash")
    key = row.preview_key if preview else row.source_key
    handle = open_asset(str(key), digest, size)
    extension = "png" if preview or photo.source_media_type == "image/png" else "jpg"
    filename = f"observation-{observation_id}-{'preview' if preview else 'source'}.{extension}"
    return StreamingResponse(
        file_chunks(handle),
        media_type=getattr(photo, f"{prefix}_media_type"),
        headers={
            "Content-Disposition": f'{"inline" if preview else "attachment"}; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Length": str(size),
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-SHA256": digest,
        },
    )


@router.get(
    "/{observation_id}/photo/preview/",
    response_class=StreamingResponse,
    responses={200: {"content": {"image/png": {}}}},
)
async def preview_photo(project_id: UUID, observation_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await photo_response(db, project_id, observation_id, True)


@router.get(
    "/{observation_id}/photo/source/",
    response_class=StreamingResponse,
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}}}},
)
async def source_photo(project_id: UUID, observation_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await photo_response(db, project_id, observation_id, False)


@router.post("/{observation_id}/reviews/", response_model=ReviewRead, status_code=201)
async def save_review(
    project_id: UUID, observation_id: UUID, payload: ReviewInput, auth: Auth, db: DB
):
    return await create_review(db, auth, project_id, observation_id, payload)


@router.get("/{observation_id}/reviews/", response_model=ReviewList)
async def reviews(
    project_id: UUID,
    observation_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    chain = await review_chain(db, project_id, observation_id)
    return ReviewList(
        items=chain[offset : offset + limit], total=len(chain), offset=offset, limit=limit
    )


@router.get("/{observation_id}/reviews/{review_id}/", response_model=ReviewRead)
async def review(project_id: UUID, observation_id: UUID, review_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return (await review_chain(db, project_id, observation_id, review_id))[-1]
