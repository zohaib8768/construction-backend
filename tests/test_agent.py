"""Real ASGI/domain/DB agent checks; no model results represented as genuine inference."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from app.agent.models import AgentEvent, Conversation
from app.core.db import session_factory
from app.projects.models import Project
from tests.conftest import PROJECT, create_project, new_client, register, write


async def setup(client, project=True):
    await register(client)
    p = await create_project(client) if project else None
    response = await write(
        client,
        "POST",
        "/api/v1/agent/conversations/",
        json={"title": "Planning", "project_id": p["id"] if p else None},
    )
    assert response.status_code == 201, response.text
    return response.json(), p


async def tool_name(client, method, suffix):
    response = await client.get("/api/v1/agent/tools/")
    assert response.status_code == 200, response.text
    return next(
        t["name"]
        for t in response.json()["tools"]
        if t["method"] == method and t["path"] == "/api/v1" + suffix
    )


async def propose(client, conversation, tool, arguments, identifier=None):
    return await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{conversation['id']}/tools/",
        json={
            "client_request_id": identifier or str(uuid4()),
            "tool": tool,
            "arguments": arguments,
        },
    )


async def confirm(client, conversation, event, **changes):
    return await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{conversation['id']}/actions/{event['id']}/confirm/",
        json={
            "input_hash": event["input_hash"],
            "confirm": True,
            "acknowledgements": event["acknowledgements"],
            **changes,
        },
    )


async def test_catalog_exact_coverage_excludes_auth_and_agent(client):
    await register(client)
    response = await client.get("/api/v1/agent/tools/")
    tools = response.json()["tools"]
    assert len(tools) == 86
    assert all(t["path"].startswith("/api/v1/projects/") for t in tools)
    assert len({t["name"] for t in tools}) == len(tools)
    assert all(t["confirmation_required"] == (t["method"] != "GET") for t in tools)
    for entry in tools:
        detail = await client.get("/api/v1/agent/tools/", params={"tool": entry["name"]})
        assert detail.status_code == 200
        assert detail.json()["tools"][0]["path"] == entry["path"]


async def test_project_creation_confirmation_duplicate_and_result(client):
    conversation, _ = await setup(client, False)
    name = await tool_name(client, "POST", "/projects/")
    identifier = str(uuid4())
    response = await propose(client, conversation, name, {"body": PROJECT}, identifier)
    assert response.status_code == 200, response.text
    event = response.json()["events"][-1]
    assert event["state"] == "pending"
    assert (await client.get("/api/v1/projects/")).json()["total"] == 0
    assert (await confirm(client, conversation, event, input_hash="0" * 64)).status_code == 422
    response = await confirm(client, conversation, event)
    assert response.status_code == 200, response.text
    result = response.json()["events"][-1]
    assert result["state"] == "completed", result
    assert result["result"]["data"]["name"] == PROJECT["name"]
    assert (await confirm(client, conversation, event)).status_code == 200
    assert (
        await propose(client, conversation, name, {"body": PROJECT}, identifier)
    ).status_code == 200
    assert (await client.get("/api/v1/projects/")).json()["total"] == 1
    assert (
        await propose(
            client, conversation, name, {"body": {**PROJECT, "name": "different"}}, identifier
        )
    ).status_code == 409


async def test_read_project_server_binding_and_validation(client):
    conversation, project = await setup(client)
    name = await tool_name(client, "GET", "/projects/{project_id}/")
    response = await propose(client, conversation, name, {})
    assert response.status_code == 200, response.text
    event = response.json()["events"][-1]
    assert event["state"] == "completed"
    assert event["result"]["data"]["id"] == project["id"]
    for arguments in (
        {"path": {"project_id": str(uuid4())}},
        {"url": "https://example.com"},
        {"query": {"unused": 1}},
    ):
        assert (await propose(client, conversation, name, arguments)).status_code == 422
    assert (await propose(client, conversation, "https://evil.test", {})).status_code == 422
    name = await tool_name(client, "POST", "/projects/")
    assert (
        await propose(client, conversation, name, {"body": {"name": "only"}})
    ).status_code == 422
    nullable = await tool_name(client, "GET", "/projects/{project_id}/estimates/")
    response = await propose(client, conversation, nullable, {"query": {"source_type": None}})
    assert response.status_code == 200, response.text
    assert response.json()["events"][-1]["result"]["http_status"] == 200


async def test_owner_private_and_tenant_project_scope(client):
    conversation, project = await setup(client)
    async with new_client() as stranger:
        await register(stranger, "stranger@example.com")
        assert (
            await stranger.get(f"/api/v1/agent/conversations/{conversation['id']}/")
        ).status_code == 404
        assert (await stranger.get("/api/v1/agent/conversations/")).json()["items"] == []
        response = await write(
            stranger, "POST", "/api/v1/agent/conversations/", json={"project_id": project["id"]}
        )
        assert response.status_code == 404


async def test_all_default_collection_reads_reuse_real_endpoint_defaults(client):
    from app.agent.catalog import catalog
    from app.main import app

    conversation, _ = await setup(client)
    tools = [
        tool
        for tool in catalog(app).values()
        if tool.method == "GET"
        and not tool.artifact
        and all(f.alias == "project_id" for f in tool.route.dependant.path_params)
        and not any(f.field_info.is_required() for f in tool.route.dependant.query_params)
    ]
    assert len(tools) >= 15
    for tool in tools:
        response = await propose(client, conversation, tool.name, {})
        assert response.status_code == 200, (tool.name, response.text)
        result = response.json()["events"][-1]["result"]
        assert result["http_status"] == 200, (tool.name, result)


async def test_context_change_cancels_and_never_replays(client):
    conversation, _ = await setup(client)
    name = await tool_name(client, "POST", "/projects/")
    event = (await propose(client, conversation, name, {"body": PROJECT})).json()["events"][-1]
    response = await write(
        client,
        "PUT",
        f"/api/v1/agent/conversations/{conversation['id']}/context/",
        json={"project_id": None},
    )
    assert response.status_code == 200, response.text
    # Earlier context evidence must not leak through a now-authorized workspace context.
    assert not any(e["id"] == event["id"] for e in response.json()["events"])
    async with session_factory() as db:
        assert (await db.get(AgentEvent, UUID(event["id"]))).state == "cancelled"
    assert (await confirm(client, conversation, event)).status_code == 200
    assert (await client.get("/api/v1/projects/")).json()["total"] == 1


async def test_old_project_evidence_is_not_returned_under_workspace_context(client):
    conversation, project = await setup(client)
    name = await tool_name(client, "GET", "/projects/{project_id}/")
    before = (await propose(client, conversation, name, {})).json()
    assert before["events"][-1]["result"]["data"]["id"] == project["id"]
    base = f"/api/v1/agent/conversations/{conversation['id']}"
    response = await write(client, "PUT", base + "/context/", json={"project_id": None})
    assert response.status_code == 200, response.text
    assert [e["kind"] for e in response.json()["events"]] == ["context"]
    reloaded = (await client.get(base + "/")).json()
    assert not any("result" in e for e in reloaded["events"])


async def test_expired_claim_becomes_uncertain_not_retried(client):
    from datetime import UTC, datetime, timedelta

    conversation, _ = await setup(client)
    name = await tool_name(client, "POST", "/projects/")
    event = (await propose(client, conversation, name, {"body": PROJECT})).json()["events"][-1]
    async with session_factory() as db:
        await db.execute(
            update(AgentEvent).where(AgentEvent.id == event["id"]).values(state="working")
        )
        await db.execute(
            update(Conversation)
            .where(Conversation.id == conversation["id"])
            .values(busy_until=datetime.now(UTC) - timedelta(seconds=1), lease_token=uuid4())
        )
        await db.commit()
    response = await confirm(client, conversation, event)
    assert response.status_code == 200, response.text
    assert response.json()["events"][-1]["state"] == "uncertain"
    async with session_factory() as db:
        assert len(list(await db.scalars(select(Project)))) == 1


async def test_actual_concept_tool_calls_domain_calculator(client):
    from tests.test_concept import concept_input

    conversation, project = await setup(client)
    name = await tool_name(client, "POST", "/projects/{project_id}/concept-models/")
    response = await propose(client, conversation, name, {"body": concept_input()})
    assert response.status_code == 200, response.text
    event = response.json()["events"][-1]
    result = await confirm(client, conversation, event)
    assert result.status_code == 200, result.text
    data = result.json()["events"][-1]["result"]["data"]
    assert data["snapshot"]["design_status"] == "conceptual"
    assert (await client.get(f"/api/v1/projects/{project['id']}/model-versions/")).json()[
        "total"
    ] == 1


async def test_attachment_tool_scope_checksum_and_delete_cleanup(client):
    from app.models.storage import asset_path

    conversation, _ = await setup(client)
    base = f"/api/v1/agent/conversations/{conversation['id']}"
    response = await write(
        client,
        "POST",
        base + "/attachments/",
        files={"file": ("notes.txt", b"Real local note", "text/plain")},
    )
    assert response.status_code == 201, response.text
    attachment = response.json()
    assert asset_path(attachment["id"]).read_bytes() == b"Real local note"
    name = await tool_name(client, "POST", "/projects/{project_id}/assets/")
    arguments = {"files": {"file": attachment["id"]}}
    event = (await propose(client, conversation, name, arguments)).json()["events"][-1]
    response = await confirm(client, conversation, event)
    assert response.status_code == 200, response.text
    result = response.json()["events"][-1]
    assert result["state"] == "completed", result
    assert result["result"]["data"]["sha256"] == attachment["sha256"]
    second = (
        await write(
            client,
            "POST",
            "/api/v1/agent/conversations/",
            json={"project_id": conversation["project_id"]},
        )
    ).json()
    assert (await propose(client, second, name, arguments)).status_code == 404
    event = (await propose(client, conversation, name, arguments)).json()["events"][-1]
    asset_path(attachment["id"]).write_bytes(b"changed")
    assert (await confirm(client, conversation, event)).status_code == 409
    assert (await write(client, "DELETE", base + "/")).status_code == 204
    assert not asset_path(attachment["id"]).exists()


async def test_project_edit_stales_proposal_and_session_revocation(client):
    from app.accounts.models import Session

    conversation, project = await setup(client)
    name = await tool_name(client, "PUT", "/projects/{project_id}/")
    event = (
        await propose(client, conversation, name, {"body": {**PROJECT, "name": "Via agent"}})
    ).json()["events"][-1]
    response = await write(
        client,
        "PUT",
        f"/api/v1/projects/{project['id']}/",
        json={**PROJECT, "name": "Changed outside agent"},
    )
    assert response.status_code == 200
    assert (await confirm(client, conversation, event)).status_code == 409
    async with session_factory() as db:
        from sqlalchemy import delete

        await db.execute(delete(Session))
        await db.commit()
    assert (
        await client.get(f"/api/v1/agent/conversations/{conversation['id']}/")
    ).status_code == 401


async def test_delete_requires_separate_acknowledgement(client):
    conversation, _ = await setup(client, False)
    project = await create_project(client)
    project_conversation = (
        await write(
            client, "POST", "/api/v1/agent/conversations/", json={"project_id": project["id"]}
        )
    ).json()
    name = await tool_name(client, "DELETE", "/projects/{project_id}/")
    event = (await propose(client, project_conversation, name, {})).json()["events"][-1]
    assert event["acknowledgements"] == ["delete"]
    assert (
        await confirm(client, project_conversation, event, acknowledgements=[])
    ).status_code == 422
    response = await confirm(client, project_conversation, event)
    assert response.status_code == 200, response.text
    assert response.json()["deleted"] is True
    assert (
        await client.get(f"/api/v1/agent/conversations/{conversation['id']}/")
    ).status_code == 200


@pytest.mark.parametrize("role", ["viewer", "editor", "reviewer"])
async def test_current_role_and_same_org_conversation_privacy(client, role):
    conversation, project = await setup(client)
    member = (
        await write(
            client,
            "POST",
            "/api/v1/auth/members",
            json={"email": "member@example.com", "password": "member-password-long"},
        )
    ).json()
    base = f"/api/v1/projects/{project['id']}"
    assert (
        await write(client, "PUT", base + "/members/", json={"user_id": member["id"], "role": role})
    ).status_code == 200
    async with new_client() as other:
        await other.post(
            "/api/v1/auth/login",
            json={"email": member["email"], "password": "member-password-long"},
        )
        assert (
            await other.get(f"/api/v1/agent/conversations/{conversation['id']}/")
        ).status_code == 404
        own = (
            await write(
                other, "POST", "/api/v1/agent/conversations/", json={"project_id": project["id"]}
            )
        ).json()
        name = await tool_name(other, "PUT", "/projects/{project_id}/")
        event = (await propose(other, own, name, {"body": PROJECT})).json()["events"][-1]
        if role == "editor":
            await write(
                client, "PUT", base + "/members/", json={"user_id": member["id"], "role": "viewer"}
            )
            assert (await confirm(other, own, event)).status_code == 409
        else:
            result = await confirm(other, own, event)
            assert result.status_code == 200, result.text
            assert result.json()["events"][-1]["result"]["http_status"] == 403
        await write(client, "DELETE", base + f"/members/{member['id']}/")
        assert (await other.get(f"/api/v1/agent/conversations/{own['id']}/")).status_code == 404
        assert (await other.get("/api/v1/agent/conversations/")).json()["items"] == []


async def test_permission_and_review_flags_require_individual_acknowledgements():
    from types import SimpleNamespace

    from app.agent.catalog import acknowledgements

    fields = acknowledgements(
        SimpleNamespace(method="POST"),
        {
            "body": {
                "confirm_hosted_image_transfer": True,
                "confirm_preview_coordinates": True,
                "decision": "verify",
                "nested": [{"confirm_review": True}],
            }
        },
    )
    assert fields == [
        "/body/confirm_hosted_image_transfer",
        "/body/confirm_preview_coordinates",
        "/body/decision",
        "/body/nested/0/confirm_review",
    ]


async def test_csrf_and_origin_are_required_even_for_read_tool_post(client):
    conversation, _ = await setup(client)
    name = await tool_name(client, "GET", "/projects/{project_id}/")
    path = f"/api/v1/agent/conversations/{conversation['id']}/tools/"
    body = {"client_request_id": str(uuid4()), "tool": name, "arguments": {}}
    assert (await client.post(path, json=body)).status_code == 403
    response = await client.post(
        path,
        headers={"Origin": "https://evil.test", "X-CSRF-Token": client.cookies.get("csrf")},
        json=body,
    )
    assert response.status_code == 403


async def test_attachment_rejects_unknown_types_and_preserves_immutable_scope(client):
    conversation, _ = await setup(client)
    base = f"/api/v1/agent/conversations/{conversation['id']}"
    response = await write(
        client,
        "POST",
        base + "/attachments/",
        files={"file": ("script.exe", b"untrusted", "application/octet-stream")},
    )
    assert response.status_code == 415
    response = await write(
        client, "POST", base + "/attachments/", files={"file": ("empty.txt", b"", "text/plain")}
    )
    assert response.status_code == 413
    attachment = (
        await write(
            client, "POST", base + "/attachments/", files={"file": ("x.txt", b"x", "text/plain")}
        )
    ).json()
    await write(client, "PUT", base + "/context/", json={"project_id": None})
    assert (await client.get(base + "/")).json()["attachments"] == []
    tool = await tool_name(client, "POST", "/projects/{project_id}/assets/")
    assert (
        await propose(client, conversation, tool, {"files": {"file": attachment["id"]}})
    ).status_code == 422


async def test_json_request_attachment_is_local_validated_and_hash_bound(client):
    import json

    conversation, _ = await setup(client, False)
    base = f"/api/v1/agent/conversations/{conversation['id']}"
    attachment = (
        await write(
            client,
            "POST",
            base + "/attachments/",
            files={"file": ("project.json", json.dumps(PROJECT).encode(), "application/json")},
        )
    ).json()
    name = await tool_name(client, "POST", "/projects/")
    response = await propose(client, conversation, name, {"body_attachment": attachment["id"]})
    assert response.status_code == 200, response.text
    event = response.json()["events"][-1]
    assert event["arguments"]["body"]["name"] == PROJECT["name"]
    assert event["body_source"]["sha256"] == attachment["sha256"]
    assert (await confirm(client, conversation, event)).json()["events"][-1]["state"] == "completed"
    assert (
        await propose(
            client, conversation, name, {"body_attachment": attachment["id"], "body": PROJECT}
        )
    ).status_code == 422


async def test_embedded_multipart_metadata_exposes_and_validates_domain_schema(client):
    conversation, _ = await setup(client)
    name = await tool_name(client, "POST", "/projects/{project_id}/site-observations/")
    detail = (await client.get("/api/v1/agent/tools/", params={"tool": name})).json()["tools"][0]
    assert "observed_at" in detail["form_metadata_schema"]["required"]
    response = await propose(
        client, conversation, name, {"body": {"metadata": "{}"}, "files": {"file": str(uuid4())}}
    )
    assert response.status_code == 422


async def test_simultaneous_confirmation_claims_business_write_once(client):
    import asyncio

    conversation, _ = await setup(client, False)
    name = await tool_name(client, "POST", "/projects/")
    event = (await propose(client, conversation, name, {"body": PROJECT})).json()["events"][-1]
    responses = await asyncio.gather(
        confirm(client, conversation, event), confirm(client, conversation, event)
    )
    assert all(response.status_code == 200 for response in responses)
    assert (await client.get("/api/v1/projects/")).json()["total"] == 1


async def test_auth_revoked_inside_inference_never_publishes_guidance(client, monkeypatch):
    from sqlalchemy import delete

    from app.accounts.models import Session
    from app.agent import planner
    from app.agent.schemas import AgentPlan
    from tests.test_agent_planner import decision, send, trace

    conversation, _ = await setup(client)

    async def revoke(context):
        async with session_factory() as db:
            await db.execute(delete(Session))
            await db.commit()
        return AgentPlan.model_validate(decision("ask", guidance="Never publish this")), trace()

    monkeypatch.setattr(planner, "plan", revoke)
    assert (await send(client, conversation)).status_code == 401
    async with session_factory() as db:
        events = list(
            await db.scalars(
                select(AgentEvent).where(AgentEvent.conversation_id == conversation["id"])
            )
        )
        assert all(event.payload.get("message") != "Never publish this" for event in events)


async def test_research_dataset_attachment_retains_human_permission_checks(client):
    import json
    from pathlib import Path

    conversation, _ = await setup(client)
    path = Path("fixtures/predictions/synthetic-baseline.json")
    dataset = json.loads(path.read_text())
    base = f"/api/v1/agent/conversations/{conversation['id']}"
    attachment = (
        await write(
            client,
            "POST",
            base + "/attachments/",
            files={"file": ("history.json", json.dumps(dataset).encode(), "application/json")},
        )
    ).json()
    name = await tool_name(client, "POST", "/projects/{project_id}/predictive-research/evaluate/")
    response = await propose(
        client,
        conversation,
        name,
        {
            "body_attachment": attachment["id"],
            "body_attachment_field": "dataset",
            "body": {"forecast": None},
        },
    )
    assert response.status_code == 200, response.text
    event = response.json()["events"][-1]
    assert "/body/dataset/permission_to_use" in event["acknowledgements"]
    assert "/body/dataset/confirm_baseline_features_only" in event["acknowledgements"]
    assert (await confirm(client, conversation, event, acknowledgements=[])).status_code == 422
    result = (await confirm(client, conversation, event)).json()["events"][-1]
    assert result["state"] == "completed", result
    assert result["result"]["data"]["authoritative"] is False
