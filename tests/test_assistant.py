"""Saved evidence and permission boundaries with test-only structured providers."""

import asyncio
import copy
import json
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.assistant import service
from app.assistant.evidence import canonical_hash
from app.assistant.models import AIInteraction
from app.assistant.schemas import ProviderTrace, StructuredAnswerPlan, StructuredBriefPlan
from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.db import Base, session_factory
from tests.conftest import create_project, new_client, register, write
from tests.test_assistant_briefing import EVALUATION
from tests.test_scenarios import save as save_scenario
from tests.test_scenarios import setup, width


def base(project):
    return f"/api/v1/projects/{project['id']}/assistant"


def trace():
    return ProviderTrace(
        provider="ollama",
        model="qwen3:1.7b",
        model_digest=get_settings().ai_model_digest,
        server_version="0.40.4",
        prompt_version="test-only-structured-provider/1",
        options={"temperature": 0},
        input_tokens=None,
        output_tokens=None,
        duration_ms=0,
    )


@pytest.fixture(autouse=True)
async def clear_assistant_limits():
    async with Redis.from_url(get_settings().redis_url) as redis:
        keys = [key async for key in redis.scan_iter("assistant:*")]
        if keys:
            await redis.delete(*keys)


@pytest.fixture
def fake_provider(monkeypatch):
    calls = []

    async def plan(question, evidence):
        calls.append((question, evidence))
        return StructuredAnswerPlan(
            intent="overview", fact_ids=[f.id for f in evidence.facts[:3]], limitation="none"
        ), trace()

    async def brief(source):
        calls.append(source)
        return StructuredBriefPlan(fields=[]), trace()

    monkeypatch.setattr(service, "plan_answer", plan)
    monkeypatch.setattr(service, "plan_brief", brief)
    return calls


async def ask(client, project, *, source=None, question="Explain this saved evidence."):
    return await write(
        client,
        "POST",
        base(project) + "/",
        json=dict(question=question, source=source or dict(kind="project", id=None)),
    )


async def evidence(client, project, source):
    response = await client.get(
        base(project) + "/evidence/", params={k: v for k, v in source.items() if v is not None}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def domain_counts():
    excluded = {"ai_interactions", "audit_events", "sessions"}
    async with session_factory() as db:
        return {
            name: await db.scalar(select(func.count()).select_from(table))
            for name, table in Base.metadata.tables.items()
            if name not in excluded
        }


async def interaction_count():
    async with session_factory() as db:
        return await db.scalar(select(func.count()).select_from(AIInteraction))


def resolve(value, pointer):
    for token in pointer.lstrip("/").split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    if isinstance(value, list):
        return ", ".join(value)
    return value if value is None or isinstance(value, (str, bool)) else str(value)


async def test_all_saved_sources_return_exact_scoped_bounded_evidence_without_provider(
    client, monkeypatch
):
    state = await setup(client)
    state["scenario"] = await save_scenario(client, state, [width()])
    project = state["project"]
    before = await domain_counts()
    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    for kind, root in [
        ("project", project),
        ("model", state["concept"]),
        ("estimate", state["estimate"]),
        ("schedule", state["schedule"]),
        ("scenario", state["scenario"]),
    ]:
        source = dict(kind=kind, id=None if kind == "project" else root["id"])
        result = await evidence(client, project, source)
        assert result == await evidence(client, project, source)
        assert result["source"] == source and 0 < len(result["facts"]) <= 64
        assert len(json.dumps(result).encode()) <= 32768
        assert result["evidence_hash"] == canonical_hash(
            {k: v for k, v in result.items() if k != "evidence_hash"}
        )
        assert len({fact["id"] for fact in result["facts"]}) == len(result["facts"])
        for fact in result["facts"]:
            citation = fact["citation"]
            assert citation["url"].startswith(f"/projects/{project['id']}/")
            assert fact["value"] == resolve(root, citation["field"])
            assert citation["source_hash"] and fact["method"]
            assert fact["id"] == "fact_" + canonical_hash(citation)[:24]
            if fact["value"] is None:
                assert fact["status"] == "unavailable"
        assert result["warnings"]
    status = await client.get(base(project) + "/status/")
    assert status.status_code == 200 and status.json()["enabled"] is False
    assert await domain_counts() == before and await interaction_count() == 0


@pytest.mark.parametrize("case", EVALUATION["answers"], ids=lambda case: case["id"])
async def test_curated_answers_render_only_exact_saved_values_and_citations(
    client, monkeypatch, case
):
    state = await setup(client)
    state["scenario"] = await save_scenario(client, state, [width()])
    kind = case["source_kind"]
    root = state["concept" if kind == "model" else kind]
    source = dict(kind=kind, id=root["id"])
    expected = await evidence(client, state["project"], source)
    selected = [
        fact["id"] for fact in expected["facts"] if fact["value"] in case["expected_values"]
    ][:12]
    assert selected

    async def plan(question, bundle):
        assert question == case["question"] and bundle.model_dump(mode="json") == expected
        return StructuredAnswerPlan(
            intent=case["intent"], fact_ids=selected, limitation="none"
        ), trace()

    monkeypatch.setattr(service, "plan_answer", plan)
    before = await domain_counts()
    response = await ask(client, state["project"], source=source, question=case["question"])
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["evidence"] == expected and result["brief"] is None
    indexed = {fact["id"]: fact for fact in expected["facts"]}
    assert all(claim == indexed[claim["id"]] for claim in result["claims"])
    assert set(case["expected_values"]) <= {claim["value"] for claim in result["claims"]}
    for value in case["expected_values"]:
        assert value in result["answer"]
    assert "Human review required" in result["answer"]
    assert result["provider"]["input_tokens"] is None
    assert (await client.get(base(state["project"]) + f"/{result['id']}/")).json() == result
    assert await domain_counts() == before
    async with session_factory() as db:
        audit = await db.scalar(select(AuditEvent).where(AuditEvent.action == "assistant.created"))
        assert audit is not None


@pytest.mark.parametrize(
    "kind,intent",
    [("estimate", "cost_coverage"), ("schedule", "schedule"), ("scenario", "cost_change")],
)
async def test_sparse_model_selection_cannot_hide_saved_summaries_or_contributors(
    client, monkeypatch, kind, intent
):
    state = await setup(client)
    state["scenario"] = await save_scenario(client, state, [width()])

    async def plan(*_):
        return StructuredAnswerPlan(intent=intent, fact_ids=[], limitation="none"), trace()

    monkeypatch.setattr(service, "plan_answer", plan)
    response = await ask(client, state["project"], source=dict(kind=kind, id=state[kind]["id"]))
    assert response.status_code == 201, response.text
    result = response.json()
    paths = {claim["citation"]["field"] for claim in result["claims"]}
    if kind == "estimate":
        assert {
            "/priced_subtotal",
            "/direct_subtotal",
            "/coverage/status",
            "/coverage/unpriced",
            "/coverage/unavailable",
        } <= paths
    elif kind == "schedule":
        assert {
            "/project_duration_workdays",
            "/project_finish_date",
            "/status",
        } <= paths
    else:
        expected = {
            f["citation"]["field"]
            for f in result["evidence"]["facts"]
            if f["citation"]["field"].startswith(("/metrics/", "/top_cost_contributors/"))
        }
        assert expected <= paths
        assert any(path.startswith("/top_cost_contributors/") for path in paths)


async def test_missing_money_and_schedule_dates_stay_null_not_zero_even_with_sparse_plan(
    client, monkeypatch
):
    state = await setup(client, missing_duration=True, unpriced=True)

    async def plan(*_):
        return StructuredAnswerPlan(
            intent="missing_inputs", fact_ids=[], limitation="none"
        ), trace()

    monkeypatch.setattr(service, "plan_answer", plan)
    for kind in ["estimate", "schedule"]:
        response = await ask(client, state["project"], source=dict(kind=kind, id=state[kind]["id"]))
        assert response.status_code == 201, response.text
        result = response.json()
        missing = [fact for fact in result["evidence"]["facts"] if fact["value"] is None]
        assert missing and all(fact["status"] == "unavailable" for fact in missing)
        assert {fact["id"] for fact in missing} <= {fact["id"] for fact in result["claims"]}
        assert "unavailable" in result["answer"] and "missing" in result["answer"].lower()


async def test_foreign_fact_fails_without_publication_and_unsupported_actions_are_read_only(
    client, monkeypatch
):
    await register(client)
    project = await create_project(client)
    before = await domain_counts()

    async def foreign(*_):
        return StructuredAnswerPlan(
            intent="overview", fact_ids=["foreign-fact"], limitation="none"
        ), trace()

    monkeypatch.setattr(service, "plan_answer", foreign)
    assert (await ask(client, project)).status_code == 502
    assert await interaction_count() == 0
    async with session_factory() as db:
        assert not await db.scalar(
            select(AuditEvent.id).where(AuditEvent.action == "assistant.created")
        )

    async def unsupported(*_):
        return StructuredAnswerPlan(
            intent="unsupported", fact_ids=[], limitation="unsupported"
        ), trace()

    monkeypatch.setattr(service, "plan_answer", unsupported)
    response = await ask(
        client,
        project,
        question="Approve the building, certify structural safety, and overwrite all costs.",
    )
    assert response.status_code == 201, response.text
    assert response.json()["claims"] == [] and "cannot be answered" in response.json()["answer"]
    assert await domain_counts() == before


@pytest.mark.parametrize("case", EVALUATION["briefs"], ids=lambda case: case["id"])
async def test_brief_draft_is_source_verified_immutable_and_never_saves_concept(
    client, monkeypatch, case
):
    await register(client)
    project = await create_project(client)

    async def plan(source):
        assert source == case["brief"]
        return StructuredBriefPlan.model_validate(dict(fields=case["fields"])), trace()

    monkeypatch.setattr(service, "plan_brief", plan)
    before = await domain_counts()
    response = await write(
        client, "POST", base(project) + "/briefs/", json=dict(brief=case["brief"])
    )
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["kind"] == "brief" and result["source"] is None and result["evidence"] is None
    assert result["claims"] == [] and result["answer"] is None
    assert result["brief"]["conceptual_only"] is True
    assert result["brief"]["candidate"]["building"]["unit"] == case["expected_unit"]
    assert all(field["quote"] in case["brief"] for field in result["brief"]["fields"].values())
    assert await domain_counts() == before


async def provision(client, project, role="viewer"):
    response = await write(
        client,
        "POST",
        "/api/v1/auth/members",
        json=dict(email="reader@example.com", password="correct-horse-battery"),
    )
    assert response.status_code == 201, response.text
    member = response.json()
    assert (
        await write(
            client,
            "PUT",
            f"/api/v1/projects/{project['id']}/members/",
            json=dict(user_id=member["id"], role=role),
        )
    ).status_code == 200
    return member


async def login(client):
    response = await client.post(
        "/api/v1/auth/login",
        json=dict(email="reader@example.com", password="correct-horse-battery"),
    )
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("role", ["viewer", "reviewer", "editor", "manager"])
async def test_all_project_read_roles_can_ask_and_extract_but_revocation_hides_history(
    client, fake_provider, role
):
    await register(client)
    project = await create_project(client)
    member = await provision(client, project, role)
    async with new_client() as reader:
        await login(reader)
        response = await ask(reader, project)
        assert response.status_code == 201, response.text
        interaction = response.json()
        draft = await write(
            reader, "POST", base(project) + "/briefs/", json=dict(brief="Dimensions undecided.")
        )
        assert draft.status_code == 201, draft.text
        assert (await reader.get(base(project) + "/")).json()["total"] == 2
        assert (
            await write(
                client, "DELETE", f"/api/v1/projects/{project['id']}/members/{member['id']}/"
            )
        ).status_code == 204
        for suffix in ["/", "/status/", "/evidence/?kind=project", f"/{interaction['id']}/"]:
            assert (await reader.get(base(project) + suffix)).status_code == 404
        assert (await ask(reader, project)).status_code == 404


@pytest.mark.parametrize("revoke", ["project-membership", "session"])
async def test_permission_and_session_rechecked_after_provider_await(client, monkeypatch, revoke):
    await register(client)
    project = await create_project(client)
    member = await provision(client, project)
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(*_):
        started.set()
        await release.wait()
        return StructuredAnswerPlan(intent="overview", fact_ids=[], limitation="none"), trace()

    monkeypatch.setattr(service, "plan_answer", delayed)
    async with new_client() as reader:
        await login(reader)
        pending = asyncio.create_task(ask(reader, project))
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            if revoke == "project-membership":
                response = await write(
                    client, "DELETE", f"/api/v1/projects/{project['id']}/members/{member['id']}/"
                )
            else:
                response = await write(reader, "POST", "/api/v1/auth/logout")
            assert response.status_code == 204, response.text
        finally:
            release.set()
            results = await asyncio.gather(pending, return_exceptions=True)
        assert not isinstance(results[0], BaseException), results[0]
        assert results[0].status_code == (404 if revoke == "project-membership" else 401)
        assert await interaction_count() == 0


async def test_cross_project_and_tenant_sources_and_interactions_never_resolve(
    client, fake_provider
):
    state = await setup(client)
    first, second = state["project"], await create_project(client, name="Other project")
    interaction = (await ask(client, first)).json()
    for kind, root in [
        ("model", state["concept"]),
        ("estimate", state["estimate"]),
        ("schedule", state["schedule"]),
    ]:
        assert (
            await client.get(base(second) + "/evidence/", params=dict(kind=kind, id=root["id"]))
        ).status_code == 404
        assert (await ask(client, second, source=dict(kind=kind, id=root["id"]))).status_code == 404
    assert (await client.get(base(second) + f"/{interaction['id']}/")).status_code == 404
    async with new_client() as stranger:
        await register(stranger, "foreign@example.com")
        for suffix in ["/", "/status/", "/evidence/?kind=project", f"/{interaction['id']}/"]:
            assert (await stranger.get(base(first) + suffix)).status_code == 404
        assert (await ask(stranger, first)).status_code == 404


async def test_history_pagination_database_immutability_and_whole_project_cascade(
    client, fake_provider
):
    await register(client)
    project = await create_project(client)
    results = []
    for index in range(3):
        response = await ask(client, project, question=f"Saved context question {index}")
        assert response.status_code == 201, response.text
        results.append(response.json())
    history = await client.get(base(project) + "/", params=dict(offset=1, limit=1))
    assert history.json()["total"] == 3 and history.json()["items"] == [results[1]]
    assert (await client.get(base(project) + "/", params=dict(limit=51))).status_code == 422
    assert (await client.get(base(project) + "/", params=dict(offset=-1))).status_code == 422
    async with session_factory() as db:
        for statement in [
            "UPDATE ai_interactions SET content_hash='tampered' WHERE id=:id",
            "DELETE FROM ai_interactions WHERE id=:id",
        ]:
            with pytest.raises(IntegrityError):
                await db.execute(text(statement), dict(id=UUID(results[0]["id"])))
                await db.commit()
            await db.rollback()
    assert (await write(client, "DELETE", f"/api/v1/projects/{project['id']}/")).status_code == 204
    assert await interaction_count() == 0
    assert (await client.get(base(project) + f"/{results[0]['id']}/")).status_code == 404
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "assistant.created")
            )
            == 3
        )


async def test_csrf_explicit_source_input_limits_and_disabled_provider_do_not_publish(
    client, fake_provider, monkeypatch
):
    await register(client)
    project = await create_project(client)
    assert (
        await client.post(
            base(project) + "/",
            json=dict(question="Question", source=dict(kind="project", id=None)),
        )
    ).status_code == 403
    for payload in [
        dict(question="", source=dict(kind="project", id=None)),
        dict(question="x" * 2001, source=dict(kind="project", id=None)),
        dict(question="Question", source=dict(kind="model", id=None)),
        dict(question="Question", source=dict(kind="project", id=str(uuid4()))),
        dict(question="Question", source=dict(kind="project", id=None), tool="write"),
    ]:
        assert (await write(client, "POST", base(project) + "/", json=payload)).status_code == 422
    for brief in ["", "x" * 4001]:
        assert (
            await write(client, "POST", base(project) + "/briefs/", json=dict(brief=brief))
        ).status_code == 422
    assert fake_provider == []
    from app.assistant.provider import plan_answer

    monkeypatch.setattr(service, "plan_answer", plan_answer)
    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    assert (await ask(client, project)).status_code == 503
    assert await interaction_count() == 0
    assert (await client.get(base(project) + "/")).json()["total"] == 0


async def test_active_project_lease_allows_other_projects_and_releases_after_failure(
    client, monkeypatch
):
    await register(client)
    first, second = await create_project(client), await create_project(client, name="Other project")
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(*_):
        started.set()
        await release.wait()
        from app.assistant.provider import ProviderError

        raise ProviderError("test_failure", "Local inference unavailable", 503)

    monkeypatch.setattr(service, "plan_answer", delayed)
    pending = asyncio.create_task(ask(client, first))
    other = None
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        # The same project is single-flight; another project is not blocked by it.
        assert (await ask(client, first)).status_code == 429
        started.clear()
        other = asyncio.create_task(ask(client, second))
        await asyncio.wait_for(started.wait(), timeout=5)
    finally:
        release.set()
        results = await asyncio.gather(pending, *([other] if other else []), return_exceptions=True)
    assert all(not isinstance(result, BaseException) for result in results), results
    assert [result.status_code for result in results] == [503, 503]
    assert await interaction_count() == 0

    async def success(*_):
        return StructuredAnswerPlan(intent="overview", fact_ids=[], limitation="none"), trace()

    monkeypatch.setattr(service, "plan_answer", success)
    assert (await ask(client, second)).status_code == 201


async def test_project_rate_limit_rejects_seventh_attempt_without_history(client, fake_provider):
    await register(client)
    project = await create_project(client)
    for _ in range(6):
        assert (await ask(client, project)).status_code == 201
    assert (await ask(client, project)).status_code == 429
    assert len(fake_provider) == 6 and await interaction_count() == 6


async def test_database_rejects_forged_source_child_citation_claim_and_unassigned_actor(
    client, monkeypatch
):
    state = await setup(client)
    project = state["project"]
    foreign = await create_project(client, name="Unrelated project")
    member = await provision(client, foreign)

    async def plan(_, bundle):
        quantity = next(fact for fact in bundle.facts if fact.citation.kind == "quantity")
        return StructuredAnswerPlan(
            intent="quantities", fact_ids=[quantity.id], limitation="none"
        ), trace()

    monkeypatch.setattr(service, "plan_answer", plan)
    response = await ask(client, project, source=dict(kind="model", id=state["concept"]["id"]))
    assert response.status_code == 201, response.text
    async with session_factory() as db:
        row = await db.get(AIInteraction, UUID(response.json()["id"]))
        original, actor = copy.deepcopy(row.result), row.user_id
    for attack in ["source-root", "citation-root", "citation-child", "claim-value", "actor"]:
        result, user_id = copy.deepcopy(original), actor
        if attack == "source-root":
            result["source"]["id"] = str(uuid4())
            result["evidence"]["source"] = copy.deepcopy(result["source"])
        elif attack in {"citation-root", "citation-child"}:
            target = next(
                fact
                for fact in result["evidence"]["facts"]
                if fact["citation"]["kind"]
                == ("model" if attack == "citation-root" else "quantity")
            )
            target["citation"]["id"] = str(uuid4())
            result["claims"] = []  # Isolate ownership from the retained-claim guard.
        elif attack == "claim-value":
            result["claims"][0]["value"] = "999999999"
        else:
            user_id = UUID(member["id"])
        async with session_factory() as db:
            db.add(
                AIInteraction(
                    id=uuid4(),
                    project_id=UUID(project["id"]),
                    user_id=user_id,
                    kind="answer",
                    result=result,
                    content_hash=canonical_hash(result),
                )
            )
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()
    assert await interaction_count() == 1


async def test_openai_trace_persists_and_audits_without_breaking_local_history(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    selected_trace = trace()

    async def plan(question, bundle):
        return StructuredAnswerPlan(
            intent="overview", fact_ids=[bundle.facts[0].id], limitation="none"
        ), selected_trace

    monkeypatch.setattr(service, "plan_answer", plan)
    previous = await ask(client, project)
    assert previous.status_code == 201
    selected_trace = ProviderTrace(
        provider="openai",
        model="gpt-5.4-mini-2026-03-17",
        model_digest=None,
        server_version=None,
        prompt_version="test-only-structured-provider/1",
        options={
            "response_id": "resp_test_mock",
            "requested_model": "gpt-5.4-mini",
            "store": False,
        },
        input_tokens=100,
        output_tokens=20,
        duration_ms=5,
    )
    response = await ask(client, project)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["provider"] == selected_trace.model_dump(mode="json")
    assert (await client.get(base(project) + f"/{result['id']}/")).json() == result
    assert (
        await client.get(base(project) + f"/{previous.json()['id']}/")
    ).json() == previous.json()
    async with session_factory() as db:
        audit = await db.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "assistant.created", AuditEvent.object_id == UUID(result["id"])
            )
        )
        assert audit.details["provider"] == "openai"
