"""Agent loop orchestration with a scripted model (not a measure of model accuracy).

Each test drives the real loop, real ASGI domain endpoints, PostgreSQL and Redis.
Only `app.agent.model.respond` is replaced; it records what the model would see.
"""

import inspect
import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.agent.model import FunctionCall, ModelTurn
from app.agent.models import AgentEvent
from app.assistant.provider import ProviderError
from app.core.db import session_factory
from tests.conftest import PROJECT, create_project, register, write


def answer(text):
    return ModelTurn(
        "resp_test",
        "test-model",
        "completed",
        text,
        [],
        [],
        {"input_tokens": 10, "output_tokens": 5},
    )


def calls(*items, text="", replay=None):
    return ModelTurn(
        "resp_test",
        "test-model",
        "completed",
        text,
        [FunctionCall(f"call_{uuid4().hex[:12]}", name, json.dumps(args)) for name, args in items],
        replay or [],
        {"input_tokens": 10, "output_tokens": 5},
    )


OVERRUNS = []


@pytest.fixture(autouse=True)
def no_unscripted_model_calls():
    """A turn swallows errors into a failed message, so check overruns explicitly."""
    OVERRUNS.clear()
    yield
    assert not OVERRUNS, "the model was called more times than scripted"


def script(monkeypatch, steps):
    """Replace the model with scripted steps; returns the recorded requests."""
    from app.agent import model

    seen = []

    async def respond(
        instructions,
        items,
        tools,
        *,
        deadline,
        tool_choice="auto",
        cache_key=None,
        emit=None,
        transport=None,
    ):
        seen.append(
            {
                "cache_key": cache_key,
                "streaming": emit is not None,
                "instructions": instructions,
                "items": json.loads(json.dumps(items)),
                "tools": [tool.get("name") or tool["type"] for tool in tools],
                "tool_choice": tool_choice,
            }
        )
        if not steps:
            OVERRUNS.append(seen[-1])
            raise AssertionError("the model was called more times than scripted")
        step = steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            step = step(seen[-1])
            if inspect.isawaitable(step):
                step = await step
        if emit is not None and step.text:
            for word in step.text.split(" "):  # Simulated deltas.
                emit("text", word + " ")
        return step

    monkeypatch.setattr(model, "respond", respond)
    return seen


def outputs(request):
    return [
        json.loads(i["output"]) for i in request["items"] if i.get("type") == "function_call_output"
    ]


async def conversation(client, project=None):
    response = await write(
        client,
        "POST",
        "/api/v1/agent/conversations/",
        json={"title": "Chat", "project_id": project["id"] if project else None},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def send(client, chat, text="hello", identifier=None):
    return await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{chat['id']}/messages/",
        json={"text": text, "client_request_id": identifier or str(uuid4())},
    )


async def confirm(client, chat, event):
    return await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{chat['id']}/actions/{event['id']}/confirm/",
        json={
            "input_hash": event["input_hash"],
            "confirm": True,
            "acknowledgements": event["acknowledgements"],
        },
    )


def concept(name="Office"):
    return {
        "name": name,
        "plot": {"width": "12", "depth": "20", "unit": "m"},
        "building": {
            "footprint_width": "8.5",
            "footprint_depth": "8",
            "storeys": 1,
            "floor_to_floor_height": "3.2",
            "unit": "m",
            "template": "rectangular",
        },
    }


async def test_show_my_projects_reads_then_answers_in_one_turn(client, monkeypatch):
    await register(client)
    project = await create_project(client, name="Syscov Gulberg")
    chat = await conversation(client)
    seen = script(
        monkeypatch,
        [calls(("list_projects", {"limit": 20})), answer("You have one project: Syscov Gulberg.")],
    )
    response = await send(client, chat, "Show my projects")
    assert response.status_code == 200, response.text
    body = response.json()
    assert not body["busy"]
    message, tool, reply = body["events"]
    # Every call of a conversation shares one prompt-cache key.
    assert {request["cache_key"] for request in seen} == {chat["id"]}
    assert (message["kind"], message["state"]) == ("message", "completed")
    assert (tool["kind"], tool["state"], tool["tool"]["name"]) == (
        "tool",
        "completed",
        "list_projects",
    )
    assert tool["result"]["data"]["items"][0]["id"] == project["id"]
    assert (reply["kind"], reply["message"], reply["guidance_only"]) == (
        "guidance",
        "You have one project: Syscov Gulberg.",
        False,
    )
    # Internal replay data never reaches the UI payload.
    assert "model_output" not in tool and "call_arguments" not in tool
    # The model saw the tool result as a function_call_output, paired by call_id.
    assert len(seen) == 2
    (result,) = outputs(seen[1])
    assert result["ok"] and result["data"]["items"][0]["name"] == "Syscov Gulberg"
    assert "list_projects" in seen[0]["tools"] and "find_tools" in seen[0]["tools"]
    assert "No project is selected" in seen[0]["instructions"]


async def test_greeting_needs_no_tool(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    script(monkeypatch, [answer("Hi! I can help with your construction projects.")])
    body = (await send(client, chat, "hi")).json()
    assert [e["kind"] for e in body["events"]] == ["message", "guidance"]
    assert body["events"][-1]["message"].startswith("Hi!")


async def test_follow_up_selects_named_project_and_reads_overview(client, monkeypatch):
    await register(client)
    project = await create_project(client, name="Syscov Gulberg")
    chat = await conversation(client)
    script(monkeypatch, [calls(("list_projects", {})), answer("You have Syscov Gulberg.")])
    await send(client, chat, "Show my projects")
    seen = script(
        monkeypatch,
        [
            calls(("select_project", {"project_id": project["id"]})),
            calls(("get_project_overview", {})),
            answer("No schedules or estimates are saved yet. Next step: create a concept."),
        ],
    )
    body = (await send(client, chat, "how is the progress on it")).json()
    assert body["project_id"] == project["id"]
    kinds = [(e["kind"], e.get("tool", {}).get("name")) for e in body["events"]]
    # Earlier workspace turn is carried into the project context.
    assert kinds[:3] == [("message", None), ("tool", "list_projects"), ("guidance", None)]
    assert ("tool", "select_project") in kinds and ("tool", "get_project_overview") in kinds
    overview = outputs(seen[2])[-1]["data"]
    assert overview["project"]["name"] == "Syscov Gulberg"
    assert overview["records"]["schedule_runs"]["total"] == 0
    assert overview["records"]["estimates"]["total"] == 0
    # The previous turn's list result is still visible to the model on the follow-up.
    assert any(o.get("data", {}).get("items") for o in outputs(seen[0]))
    assert "Selected project: Syscov Gulberg" in seen[1]["instructions"]


async def test_invalid_inputs_return_actionable_error_and_model_self_corrects(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    bad = concept()
    del bad["building"]
    seen = script(
        monkeypatch,
        [
            calls(("preview_concept", bad)),
            calls(("preview_concept", concept())),
            answer("Preview ready: 68 m² ground floor."),
        ],
    )
    body = (await send(client, chat, "3 marla office, ground floor only")).json()
    tools = [e for e in body["events"] if e["kind"] == "tool"]
    assert [t["state"] for t in tools] == ["failed", "completed"]
    error = outputs(seen[1])[0]
    assert error["ok"] is False and "building" in error["error"]
    # The preview is side-effect free, so it ran without an approval step.
    assert tools[1]["result"]["data"]["design_status"] == "conceptual"
    assert body["events"][-1]["message"].startswith("Preview ready")
    versions = (await client.get(f"/api/v1/projects/{project['id']}/model-versions/")).json()
    assert versions["total"] == 0


async def test_unknown_tool_and_bad_json_do_not_kill_the_turn(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    seen = script(
        monkeypatch,
        [
            ModelTurn(
                "r",
                "m",
                "completed",
                "",
                [
                    FunctionCall("call_a", "delete_everything", "{}"),
                    FunctionCall("call_b", "list_projects", "{oops"),
                ],
                [],
            ),
            answer("Sorry, I can't do that, but here is what I can do."),
        ],
    )
    body = (await send(client, chat, "do something")).json()
    assert body["events"][0]["state"] == "completed"
    first, second = outputs(seen[1])
    assert "find_tools" in first["error"] and "JSON object" in second["error"]


async def test_write_pauses_for_approval_then_resumes_with_result(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    script(
        monkeypatch,
        [calls(("save_concept", concept()), text="I'll save a 8.5 × 8 m single-storey concept.")],
    )
    body = (await send(client, chat, "save it")).json()
    assert not body["busy"]
    pending = next(e for e in body["events"] if e["state"] == "pending")
    assert pending["tool"]["name"] == "save_concept" and pending["input_hash"]
    assert body["events"][-1]["decision"] == "awaiting_approval"
    assert (await client.get(f"/api/v1/projects/{project['id']}/model-versions/")).json()[
        "total"
    ] == 0

    seen = script(monkeypatch, [answer("Saved concept version 1.")])
    confirmed = await confirm(client, chat, pending)
    assert confirmed.status_code == 200, confirmed.text
    events = confirmed.json()["events"]
    assert next(e for e in events if e["id"] == pending["id"])["state"] == "completed"
    assert events[-1]["message"] == "Saved concept version 1."
    assert events[0]["state"] == "completed"
    result = outputs(seen[0])[-1]
    assert result["ok"] and result["data"]["snapshot"]["design_status"] == "conceptual"
    # The commentary shown with the proposal is not duplicated in the transcript.
    texts = [i.get("content") for i in seen[0]["items"] if i.get("role") == "assistant"]
    assert texts.count("I'll save a 8.5 × 8 m single-storey concept.") == 0
    assert (await client.get(f"/api/v1/projects/{project['id']}/model-versions/")).json()[
        "total"
    ] == 1


async def test_after_approval_the_model_knows_the_proposal_is_no_longer_pending(
    client, monkeypatch
):
    """Regression: an explanation written after a bare proposal must not read as the
    model's latest words when it resumes, or it repeats "prepared for your review"."""
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    explanation = "I've prepared the concept save for your review."
    script(monkeypatch, [calls(("save_concept", concept())), answer(explanation)])
    body = (await send(client, chat, "yeah sure")).json()
    pending = next(e for e in body["events"] if e["state"] == "pending")
    # The user still sees the explanation next to the card.
    assert body["events"][-1]["message"] == explanation

    seen = script(monkeypatch, [answer("Saved the concept.")])
    events = (await confirm(client, chat, pending)).json()["events"]
    assert events[-1]["message"] == "Saved the concept."
    items = seen[0]["items"]
    call = next(
        i
        for i, item in enumerate(items)
        if item.get("type") == "function_call" and item["name"] == "save_concept"
    )
    said = [i for i, item in enumerate(items) if item.get("content") == explanation]
    assert said == [call - 1]  # Once, directly before the call it explains.
    assert json.loads(items[call + 1]["output"])["ok"] is True
    assert items[-1]["role"] == "developer"
    assert "approved 'Save concept'" in items[-1]["content"]
    assert "no longer pending" in items[-1]["content"]


async def test_declined_write_resumes_and_model_is_told(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    script(monkeypatch, [calls(("save_concept", concept())), answer("Ready to save.")])
    events = (await send(client, chat, "save")).json()["events"]
    assert events[0]["state"] == "completed"
    pending = next(e for e in events if e["state"] == "pending")
    seen = script(monkeypatch, [answer("Okay, I didn't save it.")])
    response = await write(
        client, "POST", f"/api/v1/agent/conversations/{chat['id']}/actions/{pending['id']}/cancel/"
    )
    assert response.status_code == 200, response.text
    assert response.json()["events"][-1]["message"] == "Okay, I didn't save it."
    assert outputs(seen[0])[-1]["status"] == "not_executed"
    assert "declined 'Save concept'" in seen[0]["items"][-1]["content"]


async def test_parallel_write_calls_propose_one_and_skip_the_rest(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    seen = script(
        monkeypatch,
        [
            calls(("save_concept", concept("A")), ("save_concept", concept("B"))),
            answer("- Saves concept **A** (12 × 20 m plot)."),
        ],
    )
    events = (await send(client, chat, "save two")).json()["events"]
    states = [e["state"] for e in events if e["kind"] == "tool"]
    assert states == ["pending", "cancelled"]
    # A proposal without commentary gets a text-only explanation for the user.
    assert seen[1]["tool_choice"] == "none"
    assert outputs(seen[1])[0]["status"] == "awaiting_user_approval"
    assert events[-1]["kind"] == "guidance"
    assert events[-1]["decision"] == "awaiting_approval"
    assert events[-1]["message"].startswith("- Saves concept")
    assert events[0]["state"] == "completed"


async def test_failed_proposal_explanation_keeps_the_proposal(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    script(
        monkeypatch,
        [
            calls(("save_concept", concept())),
            ProviderError("provider_unavailable", "The AI service is unavailable right now.", 503),
        ],
    )
    events = (await send(client, chat, "save it")).json()["events"]
    assert events[0]["state"] == "completed"
    assert [e["state"] for e in events if e["kind"] == "tool"] == ["pending"]
    assert not [e for e in events if e["kind"] == "guidance"]


async def test_find_tools_loads_tools_for_the_next_step(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    seen = script(
        monkeypatch,
        [
            calls(("find_tools", {"query": "calendar"})),
            calls(("list_calendars", {})),
            answer("No calendars yet."),
        ],
    )
    body = (await send(client, chat, "what calendars do we have")).json()
    assert "list_calendars" not in seen[0]["tools"] and "list_calendars" in seen[1]["tools"]
    found = outputs(seen[1])[0]
    assert any(m["name"] == "list_calendars" for m in found["matches"])
    assert [e["state"] for e in body["events"] if e["kind"] == "tool"] == ["completed", "completed"]


async def test_reasoning_items_are_replayed_before_their_calls(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque"}
    seen = script(monkeypatch, [calls(("list_projects", {}), replay=[reasoning]), answer("Done.")])
    await send(client, chat, "projects?")
    items = seen[1]["items"]
    index = items.index(reasoning)
    assert items[index + 1]["type"] == "function_call"


async def test_iteration_budget_forces_a_final_answer(client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "agent_max_iterations", 3)
    await register(client)
    chat = await conversation(client)
    seen = script(
        monkeypatch,
        [calls(("list_projects", {"offset": i})) for i in range(2)] + [answer("Summary so far.")],
    )
    body = (await send(client, chat, "loop")).json()
    assert [s["tool_choice"] for s in seen] == ["auto", "auto", "none"]
    assert body["events"][-1]["message"] == "Summary so far."


async def test_provider_failure_is_saved_and_conversation_released(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    script(
        monkeypatch,
        [ProviderError("provider_unavailable", "The AI service is unavailable right now.", 503)],
    )
    response = await send(client, chat, "hello")
    assert response.status_code == 200
    body = response.json()
    assert not body["busy"]
    assert body["events"][0]["state"] == "failed"
    assert "unavailable" in body["events"][0]["message"]
    # A retried message works and the failure is visible to the model as context.
    seen = script(monkeypatch, [answer("Hello again.")])
    assert (await send(client, chat, "hello")).json()["events"][-1]["message"] == "Hello again."
    assert any("could not complete" in str(i.get("content")) for i in seen[0]["items"])


async def test_auth_revoked_during_inference_never_publishes(client, monkeypatch):
    from sqlalchemy import delete

    from app.accounts.models import Session

    await register(client)
    chat = await conversation(client)

    async def revoke(request):
        async with session_factory() as db:
            await db.execute(delete(Session))
            await db.commit()
        return answer("Never publish this")

    script(monkeypatch, [revoke])
    assert (await send(client, chat)).status_code == 401
    async with session_factory() as db:
        events = list(
            await db.scalars(select(AgentEvent).where(AgentEvent.conversation_id == chat["id"]))
        )
        assert all(event.payload.get("message") != "Never publish this" for event in events)


async def test_project_id_is_server_bound_and_other_projects_are_unreachable(client, monkeypatch):
    from tests.conftest import new_client

    await register(client)
    project = await create_project(client)
    async with new_client() as other:
        await register(other, "other@example.com")
        foreign = await create_project(other, name="Foreign")
    chat = await conversation(client, project)
    seen = script(
        monkeypatch,
        [
            calls(
                ("get_project", {"project_id": foreign["id"]}),
                ("select_project", {"project_id": foreign["id"]}),
            ),
            answer("I can't access that project."),
        ],
    )
    body = (await send(client, chat, "open the foreign project")).json()
    assert body["project_id"] == project["id"]
    first, second = outputs(seen[1])
    assert first["ok"] is False and "project_id" in first["error"]
    assert second["ok"] is False and "list_projects" in second["error"]


async def test_duplicate_message_id_does_not_rerun(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    seen = script(monkeypatch, [answer("One.")])
    identifier = str(uuid4())
    await send(client, chat, "hi", identifier)
    again = await send(client, chat, "hi", identifier)
    assert again.status_code == 200 and len(seen) == 1


@pytest.mark.parametrize("busy", [True])
async def test_busy_conversation_rejects_a_second_turn(client, monkeypatch, busy):
    from datetime import UTC, datetime, timedelta
    from uuid import UUID

    from app.agent.models import Conversation

    await register(client)
    chat = await conversation(client)
    async with session_factory() as db:
        row = await db.get(Conversation, UUID(chat["id"]))
        row.busy_until = datetime.now(UTC) + timedelta(minutes=1)
        row.lease_token = uuid4()
        await db.commit()
    script(monkeypatch, [answer("never")])
    assert (await send(client, chat)).status_code == 409


async def test_workspace_create_project_proposal(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    script(monkeypatch, [calls(("create_project", PROJECT), text="Please review the new project.")])
    body = (await send(client, chat, "create a project called Office in PKR")).json()
    pending = next(e for e in body["events"] if e["state"] == "pending")
    assert pending["tool"]["name"] == "create_project"
    seen = script(monkeypatch, [answer("Created Office.")])
    events = (await confirm(client, chat, pending)).json()["events"]
    assert events[-1]["message"] == "Created Office."
    assert outputs(seen[0])[-1]["data"]["name"] == "Office"


# ----- Streaming and web search -------------------------------------------------------


def sse(body):
    """Parse a server-sent event stream into (event, data) pairs, skipping comments."""
    events = []
    for block in body.split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        if not lines:
            continue
        kind = next(line[7:] for line in lines if line.startswith("event: "))
        data = "\n".join(line[6:] for line in lines if line.startswith("data: "))
        events.append((kind, json.loads(data)))
    return events


async def stream(client, chat, text, identifier=None):
    return await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{chat['id']}/messages/stream/",
        json={"text": text, "client_request_id": identifier or str(uuid4())},
    )


async def test_streamed_turn_sends_progress_text_and_the_saved_conversation(client, monkeypatch):
    await register(client)
    await create_project(client, name="Syscov Gulberg")
    chat = await conversation(client)
    seen = script(
        monkeypatch,
        [calls(("list_projects", {}), text="Checking."), answer("You have one project.")],
    )
    response = await stream(client, chat, "Show my projects")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = sse(response.text)
    kinds = [kind for kind, _ in events]
    assert all(request["streaming"] for request in seen)
    # Commentary, then a step boundary and the tool, then the streamed answer and the result.
    assert kinds.index("step") < kinds.index("tool") < len(kinds) - 1
    assert ("tool", "List projects") in events
    answer_text = "".join(value for kind, value in events[kinds.index("tool") :] if kind == "text")
    assert answer_text.strip() == "You have one project."
    kind, saved = events[-1]
    assert kind == "done"
    assert saved["events"][-1]["message"] == "You have one project."
    assert saved["events"][0]["state"] == "completed" and not saved["busy"]


async def test_streamed_retry_of_a_sent_message_returns_the_saved_conversation(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    script(monkeypatch, [answer("Hello.")])
    identifier = str(uuid4())
    first = sse((await stream(client, chat, "hi", identifier)).text)
    script(monkeypatch, [])  # A retry must not call the model again.
    again = sse((await stream(client, chat, "hi", identifier)).text)
    assert [kind for kind, _ in again] == ["done"]
    assert again[0][1]["events"] == first[-1][1]["events"]


async def test_stream_rejects_a_busy_conversation_before_streaming(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    async with session_factory() as db:
        from datetime import UTC, datetime, timedelta

        from app.agent.models import Conversation

        row = await db.get(Conversation, chat["id"])
        row.busy_until = datetime.now(UTC) + timedelta(minutes=1)
        await db.commit()
    script(monkeypatch, [])
    response = await stream(client, chat, "hi")
    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/json")


async def test_stream_reports_provider_failure_and_saves_it(client, monkeypatch):
    await register(client)
    chat = await conversation(client)
    script(
        monkeypatch,
        [ProviderError("provider_quota", "The AI service is out of OpenAI credits.", 503)],
    )
    events = sse((await stream(client, chat, "hi")).text)
    kind, saved = events[-1]
    assert kind == "done"
    assert saved["events"][0]["state"] == "failed"
    assert "out of OpenAI credits" in saved["events"][0]["message"]


async def test_web_search_is_offered_and_cited_sources_are_saved(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    cited = ModelTurn(
        "resp_test",
        "test-model",
        "completed",
        "Cement is about PKR 1,450 per bag in Lahore ([Example](https://example.com/cement)).",
        [],
        [],
        {"input_tokens": 10, "output_tokens": 5},
        sources=[{"url": "https://example.com/cement", "title": "Cement prices"}],
        searches=["cement price per bag Lahore"],
    )
    seen = script(monkeypatch, [cited])
    events = (await send(client, chat, "cement price in Lahore?")).json()["events"]
    assert "web_search" in seen[0]["tools"]
    assert "search the web" in seen[0]["instructions"]
    reply = events[-1]
    assert reply["sources"] == [{"url": "https://example.com/cement", "title": "Cement prices"}]
    assert reply["searches"] == ["cement price per bag Lahore"]


async def test_web_search_can_be_disabled(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "agent_web_search", False)
    await register(client)
    chat = await conversation(client)
    seen = script(monkeypatch, [answer("No web access.")])
    await send(client, chat, "search the web")
    assert "web_search" not in seen[0]["tools"]
    assert "no web access" in seen[0]["instructions"]


async def test_approval_and_decline_stream_the_agents_continuation(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    script(monkeypatch, [calls(("save_concept", concept()), text="Saving a concept.")])
    pending = next(
        e for e in (await send(client, chat, "save")).json()["events"] if e["state"] == "pending"
    )
    seen = script(monkeypatch, [answer("Saved the concept.")])
    response = await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{chat['id']}/actions/{pending['id']}/confirm/stream/",
        json={"input_hash": pending["input_hash"], "confirm": True, "acknowledgements": []},
    )
    assert response.status_code == 200, response.text
    events = sse(response.text)
    assert seen[0]["streaming"]
    assert "".join(v for k, v in events if k == "text").strip() == "Saved the concept."
    kind, saved = events[-1]
    assert kind == "done" and saved["events"][-1]["message"] == "Saved the concept."

    script(monkeypatch, [calls(("save_concept", concept("B")), text="Saving B.")])
    pending = next(
        e for e in (await send(client, chat, "save B")).json()["events"] if e["state"] == "pending"
    )
    script(monkeypatch, [answer("Okay, not saved.")])
    response = await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{chat['id']}/actions/{pending['id']}/cancel/stream/",
    )
    kind, saved = sse(response.text)[-1]
    assert kind == "done" and saved["events"][-1]["message"] == "Okay, not saved."
    assert next(e for e in saved["events"] if e["id"] == pending["id"])["state"] == "cancelled"


async def test_a_stale_approval_is_rejected_before_streaming(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    chat = await conversation(client, project)
    script(monkeypatch, [calls(("save_concept", concept()), text="Saving.")])
    pending = next(
        e for e in (await send(client, chat, "save")).json()["events"] if e["state"] == "pending"
    )
    script(monkeypatch, [])
    response = await write(
        client,
        "POST",
        f"/api/v1/agent/conversations/{chat['id']}/actions/{pending['id']}/confirm/stream/",
        json={"input_hash": "0" * 64, "confirm": True, "acknowledgements": []},
    )
    assert response.status_code in (409, 422)
    assert response.headers["content-type"].startswith("application/json")
