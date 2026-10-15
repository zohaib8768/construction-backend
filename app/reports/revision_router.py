from uuid import UUID

from fastapi import APIRouter, Query

from app.accounts.security import Auth
from app.core.db import DB
from app.models.revision_service import find_comparison
from app.projects.access import project_access
from app.reports.revision_schemas import ReviewInput, ReviewList, ReviewRead
from app.reports.revision_service import create_review, latest_review, review_prefix

router = APIRouter(prefix="/projects/{project_id}", tags=["IFC revision reviews"])


@router.post(
    "/ifc-comparisons/{comparison_id}/reviews/", response_model=ReviewRead, status_code=201
)
async def save_review(
    project_id: UUID, comparison_id: UUID, payload: ReviewInput, auth: Auth, db: DB
):
    return await create_review(db, auth, project_id, comparison_id, payload)


@router.get("/ifc-comparisons/{comparison_id}/reviews/", response_model=ReviewList)
async def reviews(
    project_id: UUID,
    comparison_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    await find_comparison(db, project_id, comparison_id)
    latest = await latest_review(db, project_id, comparison_id)
    prefix = await review_prefix(db, project_id, comparison_id, latest.id) if latest else []
    return ReviewList(
        items=prefix[offset : offset + limit], total=len(prefix), offset=offset, limit=limit
    )


@router.get("/ifc-comparisons/{comparison_id}/reviews/{review_id}/", response_model=ReviewRead)
async def review(project_id: UUID, comparison_id: UUID, review_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return (await review_prefix(db, project_id, comparison_id, review_id))[-1]
