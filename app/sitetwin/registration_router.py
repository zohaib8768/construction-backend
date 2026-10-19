from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.accounts.security import Auth
from app.core.db import DB
from app.projects.access import project_access
from app.sitetwin.candidate_schemas import SiteCandidateInput, SiteCandidatePreview
from app.sitetwin.candidate_service import preview_candidates
from app.sitetwin.corner_schemas import SiteCornerInput, SiteCornerPreview
from app.sitetwin.corner_service import preview_corners
from app.sitetwin.match_schemas import SiteMatchInput, SiteMatchPreview
from app.sitetwin.match_service import preview_matches
from app.sitetwin.pose_schemas import SitePoseInput, SitePosePreview
from app.sitetwin.pose_service import preview_pose
from app.sitetwin.registration_models import SiteRegistration
from app.sitetwin.registration_schemas import (
    SiteRegistrationInput,
    SiteRegistrationList,
    SiteRegistrationRead,
    SiteRegistrationReferenceVertices,
    SiteRegistrationReviewInput,
    SiteRegistrationReviewList,
    SiteRegistrationReviewRead,
)
from app.sitetwin.registration_service import (
    create_registration,
    create_review,
    find_registration,
    read_registration,
    reference_vertices,
    review_chain,
)

router = APIRouter(
    prefix="/projects/{project_id}/site-registrations",
    tags=["SiteTwin supplied-calibration registrations"],
)


@router.post("/", response_model=SiteRegistrationRead, status_code=201)
async def save_registration(project_id: UUID, payload: SiteRegistrationInput, auth: Auth, db: DB):
    return await create_registration(db, auth, project_id, payload)


@router.get("/", response_model=SiteRegistrationList)
async def registrations(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    query = select(SiteRegistration).where(SiteRegistration.project_id == project_id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await db.scalars(
            query.order_by(SiteRegistration.ordinal.desc()).offset(offset).limit(limit)
        )
    ).all()
    items = []
    for row in rows:
        chain = await review_chain(db, project_id, row.id)
        items.append(read_registration(row, chain[-1] if chain else None))
    return SiteRegistrationList(items=items, total=total, offset=offset, limit=limit)


@router.get("/reference-vertices/", response_model=SiteRegistrationReferenceVertices)
async def vertices(
    project_id: UUID,
    model_version_id: UUID,
    element_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    return await reference_vertices(db, project_id, model_version_id, element_id, offset, limit)


@router.get("/{registration_id}/", response_model=SiteRegistrationRead)
async def registration(project_id: UUID, registration_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    row = await find_registration(db, project_id, registration_id)
    chain = await review_chain(db, project_id, registration_id)
    return read_registration(row, chain[-1] if chain else None)


@router.post("/estimate-pose/", response_model=SitePosePreview)
async def estimate_camera_pose(project_id: UUID, payload: SitePoseInput, auth: Auth, db: DB):
    return await preview_pose(db, auth, project_id, payload)


@router.post("/suggest-pixels/", response_model=SiteCornerPreview)
async def suggest_reference_pixels(project_id: UUID, payload: SiteCornerInput, auth: Auth, db: DB):
    return await preview_corners(db, auth, project_id, payload)


@router.post("/match-pixels/", response_model=SiteMatchPreview)
async def match_reference_pixels(project_id: UUID, payload: SiteMatchInput, auth: Auth, db: DB):
    return await preview_matches(db, auth, project_id, payload)


@router.post("/review-candidates/", response_model=SiteCandidatePreview)
async def review_photo_candidates(
    project_id: UUID, payload: SiteCandidateInput, auth: Auth, db: DB
):
    return await preview_candidates(db, auth, project_id, payload)


@router.post(
    "/{registration_id}/reviews/", response_model=SiteRegistrationReviewRead, status_code=201
)
async def save_review(
    project_id: UUID,
    registration_id: UUID,
    payload: SiteRegistrationReviewInput,
    auth: Auth,
    db: DB,
):
    return await create_review(db, auth, project_id, registration_id, payload)


@router.get("/{registration_id}/reviews/", response_model=SiteRegistrationReviewList)
async def reviews(
    project_id: UUID,
    registration_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    chain = await review_chain(db, project_id, registration_id)
    return SiteRegistrationReviewList(
        items=chain[offset : offset + limit], total=len(chain), offset=offset, limit=limit
    )


@router.get("/{registration_id}/reviews/{review_id}/", response_model=SiteRegistrationReviewRead)
async def review(project_id: UUID, registration_id: UUID, review_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return (await review_chain(db, project_id, registration_id, review_id))[-1]
