"""Durable workflow state; business operations remain in their authenticated API modules."""

import asyncio
import hashlib
import json
import os
import re
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select

from app.accounts.models import Membership, Organization, Session, User
from app.accounts.security import Principal
from app.agent.catalog import acknowledgements, digest, get_tool, needs_approval
from app.agent.models import AgentEvent, Attachment, Conversation
from app.agent.schemas import AgentRead
from app.audit.service import record
from app.core.config import get_settings
from app.models.storage import asset_path
from app.projects.access import project_access

MAX_EVENTS = 2000
# Internal payload keys used to replay the model transcript; never sent to the UI.
PRIVATE_KEYS = frozenset({"model_items", "model_output", "call_arguments"})
SKIP_KEYS = frozenset(
    {"geometry", "mesh", "vertices", "triangles", "password", "password_hash", "token", "csrf"}
)


def actor(auth):
    return (auth.user.id, auth.session.id, auth.organization.id)


async def fresh_auth(db, identity, project_id=None):
    user_id, session_id, organization_id = identity
    session = await db.scalar(
        select(Session)
        .where(Session.id == session_id, Session.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if session is None or session.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "Session expired or revoked")
    membership = await db.scalar(
        select(Membership)
        .where(Membership.user_id == user_id, Membership.organization_id == organization_id)
        .execution_options(populate_existing=True)
    )
    if membership is None:
        raise HTTPException(403, "Organization access revoked")
    user = await db.get(User, user_id)
    organization = await db.get(Organization, organization_id)
    auth = Principal(user, membership, organization, session)
    role = None
    project = None
    if project_id:
        # Refresh mutable project fields and role after external work.
        db.expire_all()
        session = await db.get(Session, session_id)
        membership = await db.get(Membership, (user_id, organization_id))
        auth = Principal(
            await db.get(User, user_id),
            membership,
            await db.get(Organization, organization_id),
            session,
        )
        project, role = await project_access(db, auth, project_id)
    scope = {
        "user": str(user_id),
        "session": str(session_id),
        "org": str(organization_id),
        "role": membership.role,
        "project_role": role,
        "project": {
            column.name: jsonable_encoder(getattr(project, column.name))
            for column in project.__table__.columns
        }
        if project
        else None,
    }
    return auth, digest(scope)


async def owner(db, identity, conversation_id, lock=False):
    row = await db.scalar(
        select(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == identity[0],
            Conversation.organization_id == identity[2],
        )
        .with_for_update()
        if lock
        else select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == identity[0],
            Conversation.organization_id == identity[2],
        )
    )
    if row is None:
        raise HTTPException(404, "Conversation not found")
    project_id = row.project_id
    auth, scope = await fresh_auth(db, identity, project_id)
    # fresh_auth refreshes state; explicitly reload the conversation under its existing lock.
    await db.refresh(row)
    return row, auth, scope


async def recover(db, row):
    if row.busy_until and row.busy_until <= datetime.now(UTC):
        events = (
            await db.scalars(
                select(AgentEvent).where(
                    AgentEvent.conversation_id == row.id, AgentEvent.state == "working"
                )
            )
        ).all()
        for event in events:
            event.state = "uncertain" if event.kind == "tool" else "failed"
            event.payload = {
                **event.payload,
                "message": "Execution was interrupted. Inspect current saved data before proposing a new action; this action will not be retried.",
            }
        row.lease_token = None
        row.busy_until = None


async def available(db, row, enforce_limit=True, required_slots=1):
    await recover(db, row)
    if row.busy_until:
        raise HTTPException(409, "This conversation already has an active operation")
    count = await db.scalar(
        select(func.count()).select_from(AgentEvent).where(AgentEvent.conversation_id == row.id)
    )
    if enforce_limit and count + required_slots > MAX_EVENTS:
        raise HTTPException(
            409, f"Conversation reached its {MAX_EVENTS}-event limit; start a new conversation"
        )


async def read(db, identity, conversation_id):
    row, _, _ = await owner(db, identity, conversation_id, True)
    await recover(db, row)
    events = (
        await db.scalars(
            select(AgentEvent)
            .where(AgentEvent.conversation_id == row.id, AgentEvent.revision == row.revision)
            .order_by(AgentEvent.created_at.desc(), AgentEvent.id.desc())
            .limit(100)
        )
    ).all()
    attachments = (
        await db.scalars(
            select(Attachment)
            .where(
                Attachment.conversation_id == row.id,
                Attachment.project_id.is_not_distinct_from(row.project_id),
            )
            .order_by(Attachment.created_at)
            .limit(30)
        )
    ).all()
    result = AgentRead(
        id=row.id,
        title=row.title,
        project_id=row.project_id,
        revision=row.revision,
        busy=bool(row.busy_until),
        events=[
            {
                "id": str(e.id),
                "client_request_id": str(e.client_request_id) if e.client_request_id else None,
                "created_at": e.created_at.isoformat(),
                "kind": e.kind,
                "state": e.state,
                "input_hash": e.input_hash,
                "expires_at": e.expires_at.isoformat() if e.expires_at else None,
                **{k: v for k, v in e.payload.items() if k not in PRIVATE_KEYS},
            }
            for e in reversed(events)
        ],
        attachments=[attachment_read(a) for a in attachments],
    )
    await db.commit()
    return result


def attachment_read(row):
    return {
        "id": str(row.id),
        "name": row.name,
        "content_type": row.content_type,
        "size": row.size,
        "sha256": row.sha256,
    }


async def duplicate(db, row, request_id, request_hash):
    event = await db.scalar(
        select(AgentEvent).where(
            AgentEvent.conversation_id == row.id, AgentEvent.client_request_id == request_id
        )
    )
    if event and event.payload.get("request_hash") != request_hash:
        raise HTTPException(409, "Request ID was already used for different input")
    return event


async def change_context(db, auth, conversation_id, project_id):
    identity = actor(auth)
    row, fresh, _ = await owner(db, identity, conversation_id, True)
    await available(db, row)
    await set_context(db, row, fresh, project_id)
    await db.commit()
    return await read(db, identity, conversation_id)


async def set_context(db, row, fresh, project_id):
    """Change only orchestration scope; callers hold the conversation lock/lease."""
    if project_id:
        await project_access(db, fresh, project_id)
    if project_id != row.project_id:
        pending = (
            await db.scalars(
                select(AgentEvent).where(
                    AgentEvent.conversation_id == row.id, AgentEvent.state == "pending"
                )
            )
        ).all()
        for event in pending:
            event.state = "cancelled"
        row.project_id = project_id
        row.revision += 1
        db.add(
            AgentEvent(
                id=uuid4(),
                conversation_id=row.id,
                kind="context",
                state="completed",
                revision=row.revision,
                payload={
                    "message": "Project context changed; earlier pending actions cancelled.",
                    "project_id": str(project_id) if project_id else None,
                },
            )
        )
        record(db, fresh, "agent.context_changed", row.id, project_id)


async def resolve_files(db, row, arguments, load=False):
    files = {}
    total = 0
    for field, attachment_id in arguments.get("files", {}).items():
        attachment = await db.scalar(
            select(Attachment).where(
                Attachment.id == UUID(attachment_id),
                Attachment.conversation_id == row.id,
                Attachment.project_id.is_not_distinct_from(row.project_id),
            )
        )
        if attachment is None:
            raise HTTPException(404, "Attachment not found in this conversation and project")
        total += attachment.size
        if total > get_settings().max_upload_bytes:
            raise HTTPException(413, "Combined tool attachments exceed the upload limit")
        if load:
            path = asset_path(str(attachment.id))
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as handle:
                    if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                        raise ValueError("Not a regular attachment")
                    data = handle.read(get_settings().max_upload_bytes + 1)
                if (
                    len(data) != attachment.size
                    or hashlib.sha256(data).hexdigest() != attachment.sha256
                ):
                    raise ValueError("Attachment checksum mismatch")
            except (OSError, ValueError):
                raise HTTPException(409, "Attachment missing or changed; upload it again") from None
            files[field] = (attachment.name, data, attachment.content_type)
    return files


async def upload(db, auth, conversation_id, file):
    identity = actor(auth)
    row, _, _ = await owner(db, identity, conversation_id, True)
    await available(db, row)
    count = await db.scalar(
        select(func.count()).select_from(Attachment).where(Attachment.conversation_id == row.id)
    )
    if count >= 30:
        raise HTTPException(409, "At most 30 attachments per conversation")
    suffix = Path(file.filename or "").suffix.lower()
    types = {
        ".csv": "text/csv",
        ".json": "application/json",
        ".ifc": "application/x-step",
        ".txt": "text/plain",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
    }
    if suffix not in types:
        raise HTTPException(415, "Supported attachments: CSV, JSON, IFC, TXT, JPEG and PNG")
    raw = await file.read(get_settings().max_upload_bytes + 1)
    await file.close()
    if not raw or len(raw) > get_settings().max_upload_bytes:
        raise HTTPException(413, "Attachment is empty or exceeds the configured upload limit")
    retained = await db.scalar(
        select(func.coalesce(func.sum(Attachment.size), 0)).where(
            Attachment.conversation_id == row.id
        )
    )
    if retained + len(raw) > 100 * 1024 * 1024:
        raise HTTPException(413, "Conversation attachments exceed the 100 MiB retention limit")
    name = re.sub(r"[^\w. -]", "_", Path(file.filename or "attachment").name)[-128:]
    attachment = Attachment(
        id=uuid4(),
        conversation_id=row.id,
        project_id=row.project_id,
        name=name,
        content_type=types[suffix],
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
    )
    path = asset_path(str(attachment.id))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        db.add(attachment)
        record(
            db,
            auth,
            "agent.attachment_added",
            attachment.id,
            row.project_id,
            {"sha256": attachment.sha256, "size": attachment.size},
        )
        await db.commit()
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return attachment_read(attachment)


def facts(value, limit=64):
    result = []

    def visit(item, pointer):
        if len(result) >= limit:
            return
        if isinstance(item, dict):
            for key, child in item.items():
                if key in {
                    "geometry",
                    "mesh",
                    "vertices",
                    "triangles",
                    "password",
                    "password_hash",
                    "token",
                    "csrf",
                    "provider",
                }:
                    continue
                visit(child, pointer + "/" + str(key).replace("~", "~0").replace("/", "~1"))
        elif isinstance(item, list):
            for index, child in enumerate(item[:20]):
                visit(child, pointer + "/" + str(index))
        elif isinstance(item, str | int | float | bool) or item is None:
            # Do not truncate a value and pretend it is exact evidence.
            if not isinstance(item, str) or len(item) <= 256:
                result.append({"index": len(result), "pointer": pointer or "/", "value": item})

    visit(value, "")
    return result


def compact(value, limit):
    """Model-facing JSON: drop heavy/secret keys, bound lists, cap total size."""

    def prune(item, depth=0):
        if isinstance(item, dict):
            return {k: prune(v, depth + 1) for k, v in item.items() if k not in SKIP_KEYS}
        if isinstance(item, list):
            kept = [prune(v, depth + 1) for v in item[:50]]
            if len(item) > 50:
                kept.append(f"... {len(item) - 50} more items omitted; page or filter for more")
            return kept
        if isinstance(item, str) and len(item) > 2000:
            return item[:2000] + "...[truncated]"
        return item

    text = json.dumps(prune(value), ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) > limit:
        text = (
            text[:limit]
            + "...[output truncated: request a narrower page (limit/offset) or a specific record]"
        )
    return text


def model_output(response, value):
    limit = get_settings().agent_tool_output_chars
    if response.is_success:
        return compact({"ok": True, "http_status": response.status_code, "data": value}, limit)
    error = value if isinstance(value, dict) else {"error": value}
    return compact(
        {
            "ok": False,
            "http_status": response.status_code,
            "error": error.get("message") or error.get("detail") or error,
            "details": error.get("details"),
        },
        limit,
    )


def saved_result(response, url):
    if response.status_code == 204:
        value = {"status": "completed", "http_status": 204}
    else:
        try:
            value = response.json()
        except ValueError:
            return {
                "status": "failed",
                "http_status": response.status_code,
                "message": "Tool returned an unsupported response type",
            }
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    exact_facts = facts(value)
    result = {
        "http_status": response.status_code,
        "status": "completed" if response.is_success else "failed",
        "source": url,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "facts": exact_facts,
    }
    result["model_output"] = model_output(response, value)
    if len(raw) <= 65536:
        result["data"] = value
    else:
        result["truncated"] = True
        result["message"] = (
            "Large result: only bounded exact fields are retained. Open the source for the complete current response."
        )
    return result


async def dispatch(request, tool, arguments, files):
    # All URLs originate in our immutable route catalog, never in model/user input.
    url = tool.url(arguments)
    if tool.artifact:
        return {
            "status": "link",
            "artifact_url": url,
            "message": "Open the authenticated application link to validate access and download; no file bytes were sent to the planner.",
            "model_output": json.dumps(
                {
                    "ok": True,
                    "link": url,
                    "note": "An authenticated download link is shown to the user in the chat.",
                }
            ),
        }
    headers = {
        name: request.headers[name]
        for name in ("cookie", "origin", "x-csrf-token")
        if name in request.headers
    }
    kwargs = (
        {"files": files, "data": arguments.get("body", {})}
        if tool.multipart
        else ({"json": arguments["body"]} if "body" in arguments else {})
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=request.app, raise_app_exceptions=False),
        base_url="http://agent.internal",
        trust_env=False,
        follow_redirects=False,
        timeout=125,
    ) as client:
        async with asyncio.timeout(125):
            response = await client.request(tool.method, url, headers=headers, **kwargs)
    return saved_result(response, url)


async def read_for_turn(db, request, row, auth, scope, tool, arguments, request_id):
    """Execute an already validated GET while the conversation's turn owns its lease."""
    if tool.confirm:
        raise HTTPException(422, "Only GET tools can run during a turn without confirmation")
    if row.lease_token is None:
        raise HTTPException(409, "The read requires an active turn")
    identity = actor(auth)
    conversation_id, project_id = row.id, row.project_id
    revision, token = row.revision, row.lease_token
    await db.commit()  # Keep the turn lease and release the DB lock during the read.
    try:
        result = await dispatch(request, tool, arguments, {})
    except Exception:
        result = {"status": "failed", "message": "This project record could not be read."}
    result.pop("model_output", None)
    row, current, fresh_scope = await owner(db, identity, conversation_id, True)
    if row.revision != revision or row.lease_token != token or fresh_scope != scope:
        raise HTTPException(409, "Project context or permissions changed during the read")

    event_id = uuid4()
    state = "completed" if result["status"] in ("completed", "link") else "failed"
    input_hash = digest({"tool": tool.name, "arguments": arguments, "revision": revision})
    db.add(
        AgentEvent(
            id=event_id,
            conversation_id=conversation_id,
            client_request_id=request_id,
            kind="tool",
            state=state,
            revision=revision,
            input_hash=input_hash,
            auth_hash=scope,
            payload={
                "tool": tool.summary(),
                "arguments": arguments,
                "request_hash": digest({"tool": tool.name, "arguments": arguments}),
                "result": result,
            },
        )
    )
    record(
        db,
        current,
        "agent." + state,
        event_id,
        project_id,
        {"input_hash": input_hash, "tool": tool.name},
    )
    return row, current


async def prepare_arguments(db, row, tool, submitted):
    """Expand an optional JSON body attachment, validate inputs and check attachment scope."""
    submitted = dict(submitted)
    body_source = None
    if "body_attachment" in submitted:
        field = submitted.pop("body_attachment_field", None)
        if tool.multipart or (field is None and "body" in submitted and submitted["body"]):
            raise HTTPException(
                422,
                "A JSON body attachment replaces body, or fills an explicit body_attachment_field; it is not a multipart input",
            )
        if field is not None and (
            not isinstance(field, str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", field)
            or not isinstance(submitted.get("body", {}), dict)
            or field in submitted.get("body", {})
        ):
            raise HTTPException(
                422, "body_attachment_field must be a new, explicit top-level JSON body field"
            )
        identifier = submitted.pop("body_attachment")
        try:
            identifier = str(UUID(identifier))
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(422, "body_attachment must be an attachment UUID") from None
        loaded = await resolve_files(db, row, {"files": {"body": identifier}}, True)
        name, raw, content_type = loaded["body"]
        if content_type != "application/json" or len(raw) > 1024 * 1024:
            raise HTTPException(422, "JSON request attachment must be a JSON file of at most 1 MiB")
        from app.assistant.provider import strict_json

        try:
            parsed = strict_json(raw)
            submitted["body"] = (
                parsed if field is None else {**submitted.get("body", {}), field: parsed}
            )
        except (ValueError, RecursionError):
            raise HTTPException(422, "Request attachment must contain strict JSON") from None
        body_source = {
            "id": identifier,
            "name": name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "field": field,
        }
    arguments = tool.validate(submitted, row.project_id)
    await resolve_files(db, row, arguments)
    return arguments, body_source


def proposal_event(row, scope, tool, arguments, body_source, request_id, request_hash, **extra):
    return AgentEvent(
        id=uuid4(),
        created_at=datetime.now(UTC),
        conversation_id=row.id,
        client_request_id=request_id,
        kind="tool",
        state="pending",
        revision=row.revision,
        input_hash=digest({"tool": tool.name, "arguments": arguments, "revision": row.revision}),
        auth_hash=scope,
        expires_at=datetime.now(UTC) + timedelta(minutes=15),
        payload={
            "request_hash": request_hash,
            "body_source": body_source,
            "tool": tool.summary(),
            "arguments": arguments,
            "acknowledgements": acknowledgements(tool, arguments),
            **extra,
        },
    )


async def propose(db, request, auth, conversation_id, payload):
    identity = actor(auth)
    row, current, scope = await owner(db, identity, conversation_id, True)
    request_hash = digest({"tool": payload.tool, "arguments": payload.arguments})
    existing = await duplicate(db, row, payload.client_request_id, request_hash)
    if existing:
        await db.rollback()
        return await read(db, identity, conversation_id)
    await available(db, row)
    tool = get_tool(request.app, payload.tool)
    arguments, body_source = await prepare_arguments(db, row, tool, payload.arguments)
    event = proposal_event(
        row, scope, tool, arguments, body_source, payload.client_request_id, request_hash
    )
    db.add(event)
    record(
        db,
        current,
        "agent.proposed",
        event.id,
        row.project_id,
        {"input_hash": event.input_hash, "tool": tool.name},
    )
    await db.commit()
    if not needs_approval(tool, arguments):
        return await execute(db, request, identity, conversation_id, event.id, None)
    return await read(db, identity, conversation_id)


async def execute(db, request, identity, conversation_id, event_id, confirmation):
    row, current, scope = await owner(db, identity, conversation_id, True)
    await recover(db, row)
    event = await db.scalar(
        select(AgentEvent)
        .where(AgentEvent.id == event_id, AgentEvent.conversation_id == row.id)
        .with_for_update()
    )
    if event is None:
        raise HTTPException(404, "Action not found")
    if event.state != "pending":
        # At-most-once: completed, failed and uncertain actions are never replayed.
        await db.rollback()
        return await read(db, identity, conversation_id)
    await available(db, row)
    if (
        event.revision != row.revision
        or event.auth_hash != scope
        or event.expires_at <= datetime.now(UTC)
    ):
        event.state = "cancelled"
        await db.commit()
        raise HTTPException(
            409, "Proposal expired or its project/session/permissions changed; propose again"
        )
    tool = get_tool(request.app, event.payload["tool"]["name"])
    if needs_approval(tool, event.payload["arguments"]) and (
        confirmation is None
        or not confirmation.confirm
        or confirmation.input_hash != event.input_hash
        or set(confirmation.acknowledgements) != set(event.payload["acknowledgements"])
    ):
        raise HTTPException(
            422, "Review the exact inputs and explicitly acknowledge every consent/review field"
        )
    arguments = event.payload["arguments"]
    expected_hash = digest({"tool": tool.name, "arguments": arguments, "revision": row.revision})
    if event.input_hash != expected_hash:
        raise HTTPException(409, "Proposal integrity check failed")
    files = await resolve_files(db, row, arguments, True)
    event.state = "working"
    token = uuid4()
    row.lease_token, row.busy_until = token, datetime.now(UTC) + timedelta(seconds=180)
    event_id, project_id = event.id, row.project_id
    record(
        db,
        current,
        "agent.executing",
        event_id,
        project_id,
        {"input_hash": event.input_hash, "tool": tool.name},
    )
    await db.commit()  # Durable claim BEFORE entering an independently committing domain endpoint.
    try:
        result = await dispatch(request, tool, arguments, files)
        state = "completed" if result["status"] in ("completed", "link") else "failed"
        if result.get("http_status", 0) >= 500:
            state = "uncertain"  # A 500 may follow a domain commit. Never automatically repeat it.
    except (Exception, asyncio.CancelledError):
        result = {
            "status": "uncertain",
            "message": "Operation interrupted. Inspect saved data before proposing another action; no automatic retry.",
        }
        state = "uncertain"
    await db.rollback()
    # A project-delete tool cascades the conversation. The successful deletion itself is authoritative.
    present = await db.scalar(select(Conversation.id).where(Conversation.id == conversation_id))
    if present is None:
        return {"deleted": True, "result": result}
    row, current, _ = await owner(db, identity, conversation_id, True)
    event = await db.get(AgentEvent, event_id)
    if row.lease_token != token:
        raise HTTPException(409, "Execution lease expired; inspect current saved data")
    event.state = state
    output = result.pop("model_output", None)
    event.payload = {
        **event.payload,
        "result": result,
        **({"model_output": output} if output else {}),
    }
    row.lease_token, row.busy_until = None, None
    record(
        db,
        current,
        "agent." + state,
        event_id,
        project_id,
        {"input_hash": event.input_hash, "tool": tool.name},
    )
    await db.commit()
    return await read(db, identity, conversation_id)
