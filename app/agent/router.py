from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, select

from app.accounts.security import Auth
from app.agent import service
from app.agent.catalog import EXCLUSIONS, catalog, get_tool
from app.agent.models import AgentEvent, Attachment, Conversation
from app.agent.schemas import (
    AgentRead,
    AttachmentRead,
    CatalogRead,
    ConfirmInput,
    ContextInput,
    ConversationInput,
    ConversationList,
    DeletedRead,
    MessageInput,
    RenameInput,
    ToolInput,
)
from app.audit.service import record
from app.core.db import DB
from app.models.storage import asset_path
from app.projects.access import project_access

router = APIRouter(prefix="/agent", tags=["Project agent"])


@router.get("/tools/", response_model=CatalogRead)
async def tools(request: Request, auth: Auth, tool: str | None = Query(None, max_length=64)):
    return CatalogRead(
        tools=[get_tool(request.app, tool).describe()]
        if tool
        else [value.summary() for value in catalog(request.app).values()],
        exclusions=EXCLUSIONS,
    )


@router.get("/conversations/", response_model=ConversationList)
async def conversations(auth: Auth, db: DB):
    rows = (
        await db.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == auth.user.id,
                Conversation.organization_id == auth.organization.id,
            )
            .order_by(Conversation.created_at.desc())
            .limit(100)
        )
    ).all()
    items = []
    for row in rows:
        if row.project_id:
            try:
                await project_access(db, auth, row.project_id)
            except HTTPException:
                continue
        items.append(
            {
                "id": str(row.id),
                "title": row.title,
                "project_id": str(row.project_id) if row.project_id else None,
                "created_at": row.created_at.isoformat(),
            }
        )
    return {"items": items, "total": len(items)}


@router.post("/conversations/", response_model=AgentRead, status_code=201)
async def create(payload: ConversationInput, auth: Auth, db: DB):
    identity = service.actor(auth)
    if payload.project_id:
        await project_access(db, auth, payload.project_id)
    count = await db.scalar(
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.user_id == identity[0], Conversation.organization_id == identity[2])
    )
    if count >= 100:
        raise HTTPException(409, "Keep at most 100 conversations; delete an old conversation first")
    row = Conversation(
        id=uuid4(),
        organization_id=auth.organization.id,
        user_id=auth.user.id,
        title=payload.title.strip() or "Project conversation",
        project_id=payload.project_id,
        revision=0,
    )
    db.add(row)
    record(db, auth, "agent.conversation_created", row.id, row.project_id)
    await db.commit()
    return await service.read(db, identity, row.id)


@router.get("/conversations/{conversation_id}/", response_model=AgentRead)
async def conversation(conversation_id: UUID, auth: Auth, db: DB):
    return await service.read(db, service.actor(auth), conversation_id)


@router.put("/conversations/{conversation_id}/", response_model=AgentRead)
async def rename(conversation_id: UUID, payload: RenameInput, auth: Auth, db: DB):
    identity = service.actor(auth)
    row, current, _ = await service.owner(db, identity, conversation_id, True)
    await service.available(db, row, enforce_limit=False)
    row.title = payload.title
    record(db, current, "agent.conversation_renamed", row.id, row.project_id)
    await db.commit()
    return await service.read(db, identity, conversation_id)


@router.put("/conversations/{conversation_id}/context/", response_model=AgentRead)
async def context(conversation_id: UUID, payload: ContextInput, auth: Auth, db: DB):
    return await service.change_context(db, auth, conversation_id, payload.project_id)


@router.delete("/conversations/{conversation_id}/", status_code=204)
async def remove(conversation_id: UUID, auth: Auth, db: DB):
    row, current, _ = await service.owner(db, service.actor(auth), conversation_id, True)
    await service.available(db, row, enforce_limit=False)
    attachment_ids = list(
        await db.scalars(select(Attachment.id).where(Attachment.conversation_id == row.id))
    )
    record(db, current, "agent.conversation_deleted", row.id, row.project_id)
    await db.delete(row)
    await db.commit()
    for identifier in attachment_ids:
        asset_path(str(identifier)).unlink(missing_ok=True)


@router.post("/conversations/{conversation_id}/tools/", response_model=AgentRead | DeletedRead)
async def tool(conversation_id: UUID, payload: ToolInput, request: Request, auth: Auth, db: DB):
    return await service.propose(db, request, auth, conversation_id, payload)


@router.post(
    "/conversations/{conversation_id}/actions/{event_id}/confirm/",
    response_model=AgentRead | DeletedRead,
)
async def confirm(
    conversation_id: UUID,
    event_id: UUID,
    payload: ConfirmInput,
    request: Request,
    auth: Auth,
    db: DB,
):
    return await service.execute(
        db, request, service.actor(auth), conversation_id, event_id, payload
    )


@router.post(
    "/conversations/{conversation_id}/actions/{event_id}/cancel/", response_model=AgentRead
)
async def cancel(conversation_id: UUID, event_id: UUID, auth: Auth, db: DB):
    identity = service.actor(auth)
    row, current, _ = await service.owner(db, identity, conversation_id, True)
    await service.available(db, row, enforce_limit=False)
    event = await db.scalar(
        select(AgentEvent)
        .where(AgentEvent.id == event_id, AgentEvent.conversation_id == row.id)
        .with_for_update()
    )
    if event is None:
        raise HTTPException(404, "Action not found")
    if event.state == "pending":
        event.state = "cancelled"
        record(db, current, "agent.cancelled", event.id, row.project_id)
    await db.commit()
    return await service.read(db, identity, conversation_id)


@router.post(
    "/conversations/{conversation_id}/attachments/", response_model=AttachmentRead, status_code=201
)
async def attachment(
    conversation_id: UUID, auth: Auth, db: DB, file: Annotated[UploadFile, File()]
):
    return await service.upload(db, auth, conversation_id, file)


@router.post("/conversations/{conversation_id}/messages/", response_model=AgentRead)
async def message(
    conversation_id: UUID, payload: MessageInput, request: Request, auth: Auth, db: DB
):
    from app.agent.planner import turn

    return await turn(db, request, auth, conversation_id, payload)
