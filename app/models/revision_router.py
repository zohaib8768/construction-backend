from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import load_only

from app.accounts.security import Auth
from app.core.db import DB
from app.models.revision_models import IfcComparison
from app.models.revision_schemas import (
    ComparisonInput,
    ComparisonList,
    ComparisonRead,
    ComparisonSummary,
)
from app.models.revision_service import (
    create_comparison,
    find_comparison,
    read_comparison,
    read_summary,
)
from app.projects.access import project_access
from app.reports.revision_service import latest_review, read_review, review_prefix

router = APIRouter(prefix="/projects/{project_id}", tags=["IFC revisions"])


@router.post("/ifc-comparisons/", response_model=ComparisonRead, status_code=201)
async def save_comparison(project_id: UUID, payload: ComparisonInput, auth: Auth, db: DB):
    return await create_comparison(db, auth, project_id, payload)


@router.get("/ifc-comparisons/", response_model=ComparisonList)
async def comparisons(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    query = select(IfcComparison).where(IfcComparison.project_id == project_id)
    # Histories need root metadata, not up to 16 MiB of frozen evidence per row.
    columns = [
        getattr(IfcComparison, field)
        for field in ComparisonSummary.model_fields
        if field not in {"review_status", "latest_review_id"}
    ]
    rows = (
        await db.scalars(
            query.options(load_only(*columns))
            .order_by(IfcComparison.ordinal.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    items = []
    for row in rows:
        latest = await latest_review(db, project_id, row.id)
        items.append(read_summary(row, read_review(latest) if latest else None))
    return ComparisonList(
        items=items,
        total=await db.scalar(select(func.count()).select_from(query.subquery())),
        offset=offset,
        limit=limit,
    )


@router.get("/ifc-comparisons/{comparison_id}/", response_model=ComparisonRead)
async def comparison(project_id: UUID, comparison_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    row = await find_comparison(db, project_id, comparison_id)
    latest = await latest_review(db, project_id, comparison_id)
    verified_latest = (
        (await review_prefix(db, project_id, comparison_id, latest.id))[-1] if latest else None
    )
    return read_comparison(row, verified_latest)
