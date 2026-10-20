"""Private chat metadata management uses real authorization and persistence, without AI."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.agent.models import AgentEvent, Conversation
from app.audit.models import AuditEvent
from app.core.db import session_factory
from app.models.storage import asset_path
from tests.conftest import PROJECT, new_client, register, write
from tests.test_agent import propose, setup, tool_name


async def test_rename_persists_without_changing_pending_action_or_project(client):
    conversation, project = await setup(client)
    base = f"/api/v1/agent/conversations/{conversation['id']}/"
    tool = await tool_name(client, "PUT", "/projects/{project_id}/")
    before = (
        await propose(client, conversation, tool, {"body": {**PROJECT, "name": "Reviewed name"}})
    ).json()
    response = await write(client, "PUT", base, json={"title": "  Estimate discussion  "})
    assert response.status_code == 200, response.text
    after = response.json()
    assert after == {**before, "title": "Estimate discussion"}
    assert (await client.get(base)).json() == after
    assert (await client.get("/api/v1/agent/conversations/")).json()["items"][0]["title"] == after[
        "title"
    ]
    assert (await client.get(f"/api/v1/projects/{project['id']}/")).json()["name"] == project[
        "name"
    ]
    async with session_factory() as db:
        audit = await db.scalar(
            select(AuditEvent).where(AuditEvent.action == "agent.conversation_renamed")
        )
        assert str(audit.object_id) == conversation["id"]


@pytest.mark.parametrize("title", ["", "   ", "x" * 121, None, 123])
async def test_rename_rejects_invalid_names(client, title):
    conversation, _ = await setup(client, False)
    base = f"/api/v1/agent/conversations/{conversation['id']}/"
    assert (await write(client, "PUT", base, json={"title": title})).status_code == 422
    assert (await client.get(base)).json()["title"] == "Planning"


async def test_rename_requires_session_csrf_and_title_only(client):
    conversation, _ = await setup(client, False)
    base = f"/api/v1/agent/conversations/{conversation['id']}/"
    async with new_client() as stranger:
        assert (await stranger.put(base, json={"title": "No"})).status_code == 401
    assert (await client.put(base, json={"title": "No"})).status_code == 403
    assert (
        await write(client, "PUT", base, json={"title": "No", "project_id": None})
    ).status_code == 422


@pytest.mark.parametrize("same_org", [True, False])
async def test_other_users_cannot_rename_or_delete_private_chats(client, same_org):
    conversation, project = await setup(client)
    base = f"/api/v1/agent/conversations/{conversation['id']}/"
    async with new_client() as other:
        if same_org:
            member = (
                await write(
                    client,
                    "POST",
                    "/api/v1/auth/members",
                    json={"email": "member@example.com", "password": "member-password-long"},
                )
            ).json()
            await write(
                client,
                "PUT",
                f"/api/v1/projects/{project['id']}/members/",
                json={"user_id": member["id"], "role": "viewer"},
            )
            await other.post(
                "/api/v1/auth/login",
                json={"email": member["email"], "password": "member-password-long"},
            )
        else:
            await register(other, "other@example.com")
        assert (await write(other, "PUT", base, json={"title": "Hijacked"})).status_code == 404
        assert (await write(other, "DELETE", base)).status_code == 404
    assert (await client.get(base)).json()["title"] == "Planning"


async def test_busy_chat_rejects_rename_and_delete(client):
    conversation, _ = await setup(client, False)
    base = f"/api/v1/agent/conversations/{conversation['id']}/"
    async with session_factory() as db:
        await db.execute(
            update(Conversation)
            .where(Conversation.id == conversation["id"])
            .values(lease_token=uuid4(), busy_until=datetime.now(UTC) + timedelta(minutes=2))
        )
        await db.commit()
    assert (await write(client, "PUT", base, json={"title": "No"})).status_code == 409
    assert (await write(client, "DELETE", base)).status_code == 409


async def test_full_chat_can_be_renamed_and_deleted_without_deleting_project(client):
    conversation, project = await setup(client)
    base = f"/api/v1/agent/conversations/{conversation['id']}/"
    uploaded = (
        await write(
            client,
            "POST",
            base + "attachments/",
            files={"file": ("note.txt", b"Private chat note", "text/plain")},
        )
    ).json()
    path = asset_path(uploaded["id"])
    assert path.exists()
    async with session_factory() as db:
        db.add_all(
            [
                AgentEvent(
                    conversation_id=conversation["id"],
                    kind="assistant",
                    state="completed",
                    revision=0,
                    payload={"message": "Saved"},
                )
                for _ in range(300)
            ]
        )
        await db.commit()
    assert (
        await write(client, "PUT", base, json={"title": "Archived discussion"})
    ).status_code == 200
    assert (await write(client, "DELETE", base)).status_code == 204
    assert not path.exists()
    assert (await client.get(base)).status_code == 404
    assert (await client.get("/api/v1/agent/conversations/")).json()["items"] == []
    assert (await client.get(f"/api/v1/projects/{project['id']}/")).status_code == 200
