from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.accounts.security import Auth
from app.assistant import provider, service
from app.assistant.evidence import collect_evidence
from app.assistant.models import AIInteraction
from app.assistant.schemas import (
    AssistantInput,
    AssistantList,
    AssistantRead,
    AssistantStatus,
    BriefInput,
    EvidenceBundle,
    SourceKind,
    SourceSelection,
)
from app.core.db import DB
from app.core.schemas import ErrorRead
from app.projects.access import project_access

router = APIRouter(
    prefix="/projects/{project_id}/assistant",
    tags=["assistant"],
    responses={502: {"model": ErrorRead}},
)


@router.get("/status/", response_model=AssistantStatus)
async def status(project_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    await db.rollback()
    return await provider.provider_status()


@router.get("/evidence/", response_model=EvidenceBundle)
async def evidence(project_id: UUID, kind: SourceKind, auth: Auth, db: DB, id: UUID | None = None):
    from pydantic import ValidationError

    try:
        source = SourceSelection(kind=kind, id=id)
    except ValidationError as exc:
        raise HTTPException(422, "Select a valid explicit evidence source") from exc
    return await collect_evidence(db, auth, project_id, source)


@router.post("/", response_model=AssistantRead, status_code=201)
async def ask(project_id: UUID, payload: AssistantInput, auth: Auth, db: DB):
    return await service.answer(db, auth, project_id, payload)


@router.post("/briefs/", response_model=AssistantRead, status_code=201)
async def extract(project_id: UUID, payload: BriefInput, auth: Auth, db: DB):
    return await service.brief(db, auth, project_id, payload)


@router.get("/", response_model=AssistantList)
async def history(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
):
    await project_access(db, auth, project_id)
    query = select(AIInteraction).where(AIInteraction.project_id == project_id)
    rows = (
        await db.scalars(
            query.order_by(AIInteraction.created_at.desc(), AIInteraction.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return AssistantList(
        items=[service.read_interaction(row) for row in rows],
        total=await db.scalar(select(func.count()).select_from(query.subquery())),
        offset=offset,
        limit=limit,
    )


@router.get("/{interaction_id}/", response_model=AssistantRead)
async def interaction(project_id: UUID, interaction_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    row = await db.scalar(
        select(AIInteraction).where(
            AIInteraction.id == interaction_id, AIInteraction.project_id == project_id
        )
    )
    if row is None:
        raise HTTPException(404, "Assistant interaction not found")
    return service.read_interaction(row)
