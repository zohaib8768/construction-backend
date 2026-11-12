"""Scripted planning decisions test orchestration, not model accuracy."""

import json
from uuid import uuid4

import pytest

from app.agent.schemas import AgentPlan
from app.assistant.schemas import ProviderTrace
from tests.conftest import write
from tests.test_agent import setup, tool_name


def trace():
    return ProviderTrace(
        provider="openai",
        model="synthetic-transport-test",
        model_digest=None,
        server_version=None,
        prompt_version="test-only",
        options={},
        input_tokens=1,
        output_tokens=1,
        duration_ms=1,
    )


def sequence(monkeypatch, decisions):
    from app.agent import planner

    calls = []

    async def scripted(context):
        calls.append(context)
        return AgentPlan.model_validate(decisions.pop(0)), trace()

    monkeypatch.setattr(planner, "plan", scripted)
    return calls


def decision(kind, tool=None, arguments=None, guidance=None, fact_indexes=None):
    return {
        "decision": kind,
        "tool": tool,
        "arguments_json": json.dumps(arguments) if arguments is not None else None,
        "guidance": guidance,
        "fact_indexes": fact_indexes or [],
    }


async def send(client, conversation, text="Read project", identifier=None):
    return await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{conversation['id']}/messages/",
        json={"text": text, "client_request_id": identifier or str(uuid4())},
    )


async def test_planner_inspect_read_exact_evidence_duplicate(client, monkeypatch):
    conversation, project = await setup(client)
    name = await tool_name(client, "GET", "/projects/{project_id}/")
    calls = sequence(
        monkeypatch,
        [
            decision("inspect", name),
            decision("tool", name, {}),
            decision("finish", fact_indexes=[0]),
        ],
    )
    identifier = str(uuid4())
    response = await send(client, conversation, identifier=identifier)
    assert response.status_code == 200, response.text
    events = response.json()["events"]
    assert not response.json()["busy"]
    assert any(e.get("result", {}).get("data", {}).get("id") == project["id"] for e in events)
    facts = next(e["facts"] for e in events if e["kind"] == "guidance")
    assert facts[0]["source_hash"]
    assert len(calls) == 3
    assert (await send(client, conversation, identifier=identifier)).status_code == 200
    assert len(calls) == 3


async def test_planner_write_stops_for_confirmation(client, monkeypatch):
    from tests.conftest import PROJECT

    conversation, _ = await setup(client, False)
    name = await tool_name(client, "POST", "/projects/")
    sequence(monkeypatch, [decision("inspect", name), decision("tool", name, {"body": PROJECT})])
    response = await send(client, conversation, "Create project")
    assert response.status_code == 200, response.text
    assert response.json()["events"][-1]["state"] == "pending"
    assert (await client.get("/api/v1/projects/")).json()["total"] == 0


async def test_skipped_schema_discovery_is_recovered_before_any_execution(client, monkeypatch):
    from tests.conftest import PROJECT

    conversation, _ = await setup(client, False)
    name = await tool_name(client, "POST", "/projects/")
    calls = sequence(
        monkeypatch,
        [decision("tool", name, {"body": PROJECT}), decision("ask", guidance="Review schema")],
    )
    response = await send(client, conversation, "Create a project")
    assert response.status_code == 200, response.text
    assert calls[1]["history"][-1]["inspection"]["name"] == name
    assert not any(e["kind"] == "tool" for e in response.json()["events"])
    assert not response.json()["busy"]
    assert (await client.get("/api/v1/projects/")).json()["total"] == 0


async def test_even_small_json_attachment_body_is_not_forwarded_to_text_planner(
    client, monkeypatch
):
    from tests.conftest import PROJECT
    from tests.test_agent import propose

    conversation, _ = await setup(client, False)
    base = f"/api/v1/agent/conversations/{conversation['id']}"
    attachment = (
        await write(
            client,
            "POST",
            base + "/attachments/",
            files={"file": ("private.json", json.dumps(PROJECT).encode(), "application/json")},
        )
    ).json()
    name = await tool_name(client, "POST", "/projects/")
    assert (
        await propose(client, conversation, name, {"body_attachment": attachment["id"]})
    ).status_code == 200
    calls = sequence(monkeypatch, [decision("ask", guidance="Review the pending inputs")])
    response = await send(client, conversation, "Review my proposed action")
    assert response.status_code == 200, response.text
    item = next(item for item in calls[0]["history"] if "arguments" in item)
    assert item["arguments"]["body_source"]["sha256"] == attachment["sha256"]
    assert "body" not in item["arguments"]
    assert PROJECT["name"] not in json.dumps(calls[0])


@pytest.mark.parametrize(
    "decisions",
    [
        [decision("tool", "https://evil.test", {"url": "https://evil.test"})],
        [decision("inspect", "not_a_tool")],
        [decision("finish", fact_indexes=[63])],
    ],
)
async def test_invalid_model_plan_retains_failure_no_business_write(client, monkeypatch, decisions):
    conversation, _ = await setup(client, False)
    sequence(monkeypatch, decisions)
    response = await send(client, conversation)
    assert response.status_code == 200, response.text
    assert any(e["state"] == "failed" for e in response.json()["events"])
    assert not response.json()["busy"]
    assert (await client.get("/api/v1/projects/")).json()["total"] == 0


async def test_disabled_real_provider_is_recoverable_no_fake_success(client):
    conversation, _ = await setup(client)
    response = await send(client, conversation)
    assert response.status_code == 200, response.text
    assert response.json()["events"][-1]["state"] == "failed"
    assert not response.json()["busy"]


async def test_late_inference_project_change_not_published(client, monkeypatch):
    from sqlalchemy import update

    from app.agent import planner
    from app.core.db import session_factory
    from app.projects.models import Project

    conversation, project = await setup(client)

    async def late(context):
        async with session_factory() as db:
            await db.execute(
                update(Project)
                .where(Project.id == project["id"])
                .values(name="Changed concurrently")
            )
            await db.commit()
        return AgentPlan.model_validate(
            decision("ask", guidance="Should not publish this")
        ), trace()

    monkeypatch.setattr(planner, "plan", late)
    response = await send(client, conversation)
    assert response.status_code == 409, response.text
    response = await client.get(f"/api/v1/agent/conversations/{conversation['id']}/")
    assert not any(e.get("message") == "Should not publish this" for e in response.json()["events"])


async def test_openai_agent_plan_transport_is_strict_configured_and_no_remote_tools(monkeypatch):
    import httpx
    from pydantic import SecretStr

    from app.agent import planner
    from app.assistant.provider import OpenAIProvider
    from app.core.config import get_settings
    from tests.test_openai_provider import response_payload

    settings = get_settings()
    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "openai_api_key", SecretStr("synthetic-not-a-real-key"))
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert body["model"] == settings.ai_model
        assert body["store"] is False and body["tools"] == []
        assert body["text"]["format"]["name"] == "agent_plan"
        assert body["text"]["format"]["strict"] is True
        return httpx.Response(
            200, json=response_payload(decision("ask", guidance="Which saved model?"))
        )

    monkeypatch.setattr(
        planner, "get_provider", lambda: OpenAIProvider(httpx.MockTransport(handler))
    )
    result, trace_value = await planner.plan({"groups": ["design"], "history": []})
    assert result.guidance == "Which saved model?"
    assert trace_value.options["requested_model"] == settings.ai_model
    assert len(calls) == 1


async def test_group_discovery_is_bounded_and_recoverable(client, monkeypatch):
    conversation, _ = await setup(client)
    calls = sequence(monkeypatch, [decision("inspect", "design")] * 6)
    response = await send(client, conversation, "Inspect concept tools")
    assert response.status_code == 200, response.text
    assert len(calls) == 6
    assert any("Step limit" in e.get("message", "") for e in response.json()["events"])
    assert not response.json()["busy"]


async def test_conversation_selects_named_project_without_setup_and_preserves_user_task(
    client, monkeypatch
):
    from tests.conftest import create_project

    conversation, _ = await setup(client, False)
    project = await create_project(client, name="North office")
    calls = sequence(monkeypatch, [decision("ask", guidance="Which project do you mean?")])
    first = await send(client, conversation, "Show my models")
    assert first.status_code == 200
    assert calls[0]["project_choices"] == [{"id": project["id"], "name": "North office"}]
    name = await tool_name(client, "GET", "/projects/{project_id}/")
    calls = sequence(
        monkeypatch,
        [
            decision("project", arguments={"project_id": project["id"]}),
            decision("inspect", name),
            decision("tool", name, {}),
            decision("finish", fact_indexes=[0]),
        ],
    )
    response = await send(client, conversation, "Use North office")
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["project_id"] == project["id"] and saved["revision"] == 1
    assert [e["text"] for e in saved["events"] if e["kind"] == "message"] == [
        "Show my models",
        "Use North office",
    ]
    assert any(
        e.get("result", {}).get("data", {}).get("name") == "North office" for e in saved["events"]
    )
    assert calls[1]["project_id"] == project["id"]
    assert not saved["busy"]


@pytest.mark.parametrize("selection", ["unobserved", "foreign", "extra"])
async def test_project_choice_rejects_unobserved_foreign_and_extra_arguments(
    client, monkeypatch, selection
):
    from tests.conftest import create_project, new_client, register

    conversation, _ = await setup(client, False)
    project = await create_project(client)
    identifier = str(uuid4())
    if selection == "foreign":
        async with new_client() as other:
            await register(other, "foreign-choice@example.com")
            identifier = (await create_project(other))["id"]
    args = {"project_id": project["id"] if selection == "extra" else identifier}
    if selection == "extra":
        args["password"] = "not-an-agent-input"
    sequence(monkeypatch, [decision("project", arguments=args)])
    response = await send(client, conversation)
    assert response.status_code == 200
    assert response.json()["project_id"] is None
    assert not response.json()["busy"]
    assert response.json()["events"][-1]["state"] == "failed"


async def test_project_switch_cancels_pending_actions_and_drops_previous_project_evidence(
    client, monkeypatch
):
    from tests.conftest import create_project
    from tests.test_agent import confirm, propose

    conversation, project = await setup(client)
    name = await tool_name(client, "GET", "/projects/{project_id}/")
    await propose(client, conversation, name, {})
    write_name = await tool_name(client, "PUT", "/projects/{project_id}/")
    from tests.conftest import PROJECT

    pending = (
        await propose(
            client, conversation, write_name, {"body": {**PROJECT, "name": "Old proposal"}}
        )
    ).json()["events"][-1]
    other = await create_project(client, name="South office")
    sequence(
        monkeypatch,
        [
            decision("project", arguments={"project_id": other["id"]}),
            decision("ask", guidance="What would you like to do here?"),
        ],
    )
    response = await send(client, conversation, "Switch to South office")
    assert response.status_code == 200, response.text
    assert response.json()["project_id"] == other["id"]
    assert not any(e.get("result") for e in response.json()["events"])
    assert (await confirm(client, conversation, pending)).status_code == 200
    assert (await client.get(f"/api/v1/projects/{project['id']}/")).json()["name"] == project[
        "name"
    ]


async def test_project_choices_exclude_projects_without_membership(client, monkeypatch):
    from tests.conftest import create_project, new_client, register

    conversation, project = await setup(client, False)
    own = await create_project(client, name="Accessible")
    async with new_client() as other:
        await register(other, "other-scope@example.com")
        await create_project(other, name="Private foreign project")
    calls = sequence(monkeypatch, [decision("ask", guidance="Which project?")])
    await send(client, conversation)
    assert calls[0]["project_choices"] == [{"id": own["id"], "name": "Accessible"}]


async def test_auth_names_and_injected_paths_never_become_tools(client):
    from tests.test_agent import propose

    conversation, _ = await setup(client, False)
    for name in [
        "login",
        "register",
        "change_password",
        "accounts",
        "/api/v1/auth/login",
        "/api/v1/auth/members",
    ]:
        response = await propose(client, conversation, name, {})
        assert response.status_code == 422
    tools = (await client.get("/api/v1/agent/tools/")).json()["tools"]
    assert not any("auth/" in t["path"] or t["group"].startswith("accounts") for t in tools)


async def test_catalog_denies_auth_urls_even_if_misassigned_to_an_allowed_module():
    from fastapi import FastAPI

    from app.agent.catalog import catalog

    def misplaced_account_route():
        return {"password": "must-never-be-a-tool"}

    misplaced_account_route.__module__ = "app.projects.router"
    isolated_app = FastAPI()
    isolated_app.add_api_route("/api/v1/auth/password", misplaced_account_route, methods=["POST"])
    assert catalog(isolated_app) == {}


async def test_finish_without_tool_evidence_is_not_reported_as_a_success(client, monkeypatch):
    conversation, _ = await setup(client, False)
    sequence(monkeypatch, [decision("finish")])
    response = await send(client, conversation, "Show my projects")
    assert response.status_code == 200
    events = response.json()["events"]
    assert any(event["kind"] == "message" and event["state"] == "failed" for event in events)
    assert not any(
        event.get("message") == "Exact saved tool evidence is shown below." for event in events
    )
    assert not response.json()["busy"]


async def test_saved_progress_can_be_read_during_a_pending_turn(client, monkeypatch):
    import asyncio

    from app.agent import planner

    conversation, _ = await setup(client, False)
    started, release = asyncio.Event(), asyncio.Event()

    async def waiting(context):
        started.set()
        await release.wait()
        return AgentPlan.model_validate(decision("ask", guidance="Which project?")), trace()

    monkeypatch.setattr(planner, "plan", waiting)
    identifier = str(uuid4())
    task = asyncio.create_task(send(client, conversation, identifier=identifier))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        progress = await client.get(f"/api/v1/agent/conversations/{conversation['id']}/")
        assert progress.status_code == 200
        assert progress.json()["busy"]
        message = next(event for event in progress.json()["events"] if event["kind"] == "message")
        assert message["state"] == "working"
        assert message["client_request_id"] == identifier
    finally:
        release.set()
        response = await task
    assert response.status_code == 200
    assert not response.json()["busy"]
    assert response.json()["events"][-1]["message"] == "Which project?"


async def test_planning_schema_uses_only_discovered_tool_identifiers(monkeypatch):
    from app.agent import planner

    captured = {}

    class Provider:
        async def generate(self, *args, **kwargs):
            captured.update(kwargs)
            return AgentPlan.model_validate(decision("ask", guidance="What do you need?")), trace()

    monkeypatch.setattr(planner, "get_provider", Provider)
    context = {
        "groups": ["projects"],
        "history": [
            {"inspection": {"group": "projects", "tools": [{"name": "list_projects_exact"}]}}
        ],
        "last_result": None,
    }
    await planner.plan(context)
    schema = captured["format_schema"]["properties"]
    assert schema["tool"]["enum"] == ["list_projects_exact", "projects", None]
    assert "finish" not in schema["decision"]["enum"]
    assert schema["fact_indexes"]["maxItems"] == 0
    context["last_result"] = {"status": "completed", "facts": [{"index": 0}]}
    await planner.plan(context)
    schema = captured["format_schema"]["properties"]
    assert "finish" in schema["decision"]["enum"]
    assert schema["fact_indexes"]["items"]["enum"] == [0]
