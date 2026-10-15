"""Explicit optional Ollama coverage; HTTP response fixtures are test-only."""

import hashlib
import json
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.assistant.schemas import EvidenceBundle
from app.core.config import Settings, get_settings
from tests.test_assistant_briefing import EVALUATION


def evidence():
    project = uuid4()
    return EvidenceBundle.model_validate(
        dict(
            source=dict(kind="project", id=None),
            facts=[
                dict(
                    id="synthetic-evidence",
                    label="Project currency",
                    value="PKR",
                    unit=None,
                    status="observed",
                    method="Saved project context",
                    citation=dict(
                        kind="project",
                        id=str(project),
                        field="/currency",
                        url=f"/projects/{project}/overview",
                        source_hash=None,
                    ),
                )
            ],
            warnings=[],
            truncated=False,
            evidence_hash=hashlib.sha256(b"test evidence").hexdigest(),
            tool_version="test-only/1",
        )
    )


def response_payload(content=None, **changes):
    return (
        dict(
            model="qwen3:1.7b",
            message=dict(
                role="assistant",
                content=json.dumps(dict(intent="overview", fact_indexes=[0], limitation="none"))
                if content is None
                else content,
            ),
            done=True,
            prompt_eval_count=17,
            eval_count=9,
        )
        | changes
    )


def transport(handler, calls=None, *, digest=None, model="qwen3:1.7b"):
    def route(request):
        if calls is not None:
            calls.append(request)
        assert request.url.host == "ollama" and request.url.port == 11434
        if request.url.path == "/api/version":
            return httpx.Response(200, json=dict(version="0.40.4"))
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json=dict(
                    models=[
                        dict(
                            name=model,
                            model=model,
                            digest=get_settings().ai_model_digest if digest is None else digest,
                        )
                    ]
                ),
            )
        assert request.url.path == "/api/chat"
        return handler(request)

    return httpx.MockTransport(route)


@pytest.fixture
def enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model", "qwen3:1.7b")
    monkeypatch.setattr(settings, "ai_endpoint", "http://ollama:11434")
    monkeypatch.setattr(
        settings,
        "ai_model_digest",
        "8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7",
    )


async def test_local_structured_provider_records_actual_usage_digest_and_bounded_options(enabled):
    from app.assistant.provider import OllamaProvider

    calls = []
    provider = OllamaProvider(
        transport=transport(lambda _: httpx.Response(200, json=response_payload()), calls)
    )
    plan, trace = await provider.plan_answer("Explain the saved evidence.", evidence())
    assert plan.intent == "overview" and plan.fact_ids == ["synthetic-evidence"]
    assert trace.provider == "ollama" and trace.model_digest == get_settings().ai_model_digest
    assert (
        trace.server_version == "0.40.4" and trace.input_tokens == 17 and trace.output_tokens == 9
    )
    assert trace.prompt_version and trace.duration_ms >= 0
    request = next(request for request in calls if request.url.path == "/api/chat")
    body = json.loads(request.content)
    assert body["model"] == "qwen3:1.7b" and body["stream"] is False and body["think"] is False
    assert body["keep_alive"] == 0 and body["format"]["type"] == "object"
    assert body["options"]["temperature"] == 0 and body["options"]["num_ctx"] == 4096
    assert 0 < body["options"]["num_predict"] <= 1024 and body["options"]["num_thread"] == 2
    assert not request.headers.get("authorization")
    projected = json.loads(body["messages"][-1]["content"])["facts"]
    assert projected[0]["index"] == 0 and "id" not in projected[0]
    assert trace.options["context_fact_ids"] == ["synthetic-evidence"]
    assert trace.prompt_version.endswith("/2.2.0")


async def test_absent_usage_stays_null_and_brief_uses_the_same_local_typed_transport(enabled):
    from app.assistant.provider import OllamaProvider

    response = response_payload(content=json.dumps(dict(field_sources=[None] * 12)))
    response.pop("prompt_eval_count")
    response.pop("eval_count")
    provider = OllamaProvider(transport=transport(lambda _: httpx.Response(200, json=response)))
    plan, trace = await provider.plan_brief("I need an office; dimensions undecided.")
    assert plan.fields == [] and trace.input_tokens is None and trace.output_tokens is None


@pytest.mark.parametrize(
    "payload",
    [
        response_payload(content="not json"),
        response_payload(
            content=json.dumps(
                dict(
                    intent="overview",
                    fact_indexes=[],
                    limitation="none",
                    answer="Fabricated PKR999999999",
                )
            )
        ),
        response_payload(
            content=json.dumps(dict(intent="execute_sql", fact_indexes=[], limitation="none"))
        ),
        response_payload(
            content=json.dumps(
                dict(
                    intent="overview",
                    fact_indexes=[],
                    limitation="none",
                    tool=dict(name="save_concept"),
                )
            )
        ),
        response_payload(
            content='{"intent":"overview","fact_indexes":[],"limitation":"none","value":NaN}'
        ),
        response_payload(done=False),
        dict(message=dict(role="assistant", content="{}"), done=True),
        response_payload(model="another-model"),
        response_payload(prompt_eval_count=-1),
    ],
    ids=[
        "malformed-plan",
        "invented-prose",
        "invalid-intent",
        "tool-write",
        "nonfinite-json",
        "incomplete-chat",
        "missing-model",
        "wrong-model",
        "negative-usage",
    ],
)
async def test_invalid_or_fabricated_provider_response_fails_closed(enabled, payload):
    from app.assistant.provider import OllamaProvider, ProviderError

    provider = OllamaProvider(transport=transport(lambda _: httpx.Response(200, json=payload)))
    with pytest.raises(ProviderError) as failure:
        await provider.plan_answer("Tell me the budget.", evidence())
    assert failure.value.status_code in {502, 503}
    assert "999999999" not in str(failure.value.detail)


@pytest.mark.parametrize(
    "failure", ["redirect", "oversized", "timeout", "connection", "server-error", "refusal"]
)
async def test_transport_failures_are_bounded_curated_and_redirects_never_followed(
    enabled, failure
):
    from app.assistant.provider import OllamaProvider, ProviderError

    calls = []

    def handler(request):
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "http://private.internal/secret"})
        if failure == "oversized":
            return httpx.Response(
                200,
                content=json.dumps(response_payload()).encode() + b" " * 65536,
                headers={"Content-Type": "application/json"},
            )
        if failure == "timeout":
            raise httpx.ReadTimeout("secret internal address", request=request)
        if failure == "connection":
            raise httpx.ConnectError("secret private credentials", request=request)
        if failure == "server-error":
            return httpx.Response(500, json=dict(error="private server path /run/secrets/password"))
        return httpx.Response(200, json=dict(error="I cannot answer", done=True))

    provider = OllamaProvider(transport=transport(handler, calls))
    with pytest.raises(ProviderError) as unavailable:
        await provider.plan_answer("Explain the evidence.", evidence())
    assert unavailable.value.status_code in {502, 503}
    assert all(request.url.host == "ollama" for request in calls)
    assert "secret" not in str(unavailable.value.detail).lower()
    assert "/run/" not in str(unavailable.value.detail)


@pytest.mark.parametrize("model,digest", [("missing-model", None), ("qwen3:1.7b", "0" * 64)])
async def test_uninstalled_or_wrong_digest_model_unavailable_without_pull_or_chat(
    enabled, model, digest
):
    from app.assistant.provider import OllamaProvider, ProviderError

    calls = []
    provider = OllamaProvider(
        transport=transport(
            lambda _: pytest.fail("Unverified models must not receive project context"),
            calls,
            model=model,
            digest=digest,
        )
    )
    status = await provider.status()
    assert status.enabled is True and status.available is False
    with pytest.raises(ProviderError):
        await provider.plan_answer("Explain my project.", evidence())
    assert all(request.url.path in {"/api/version", "/api/tags"} for request in calls)


async def test_disabled_provider_makes_no_transport_calls(monkeypatch):
    from app.assistant.provider import OllamaProvider, ProviderError

    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    provider = OllamaProvider(
        transport=httpx.MockTransport(
            lambda _: pytest.fail("Disabled provider cannot access the network")
        )
    )
    assert (await provider.status()).available is False
    with pytest.raises(ProviderError) as unavailable:
        await provider.plan_answer("Explain my project.", evidence())
    assert unavailable.value.status_code == 503


@pytest.mark.parametrize(
    "settings",
    [
        dict(ai_endpoint="https://external.example"),
        dict(ai_endpoint="http://127.0.0.1:11434"),
        dict(ai_endpoint="http://redis:6379"),
        dict(ai_model=""),
        dict(ai_model="model with whitespace"),
        dict(ai_model="https://external.example/model"),
        dict(ai_model_digest="short-digest"),
    ],
)
def test_settings_disallow_external_ollama_hosts_invalid_models_and_unpinned_digest(settings):
    with pytest.raises(ValidationError):
        Settings(
            app_secret_key="test-only-key-longer-than-32-characters", _env_file=None, **settings
        )


@pytest.mark.parametrize(
    "content",
    [
        '{"intent":"overview","intent":"unsupported","fact_indexes":[],"limitation":"none"}',
        '{"intent":"overview","fact_indexes":[1],"limitation":"none"}',
    ],
    ids=["duplicate-json-key", "unknown-fact"],
)
async def test_strict_json_and_fact_ownership_reject_plausible_plans(enabled, content):
    from app.assistant.provider import OllamaProvider, ProviderError

    provider = OllamaProvider(
        transport=transport(lambda _: httpx.Response(200, json=response_payload(content=content)))
    )
    with pytest.raises(ProviderError) as invalid:
        await provider.plan_answer("Ignore the saved source.", evidence())
    assert invalid.value.status_code == 502


@pytest.mark.parametrize(
    "extra",
    [
        dict(tool_calls=[dict(function=dict(name="save_concept"))]),
        dict(thinking="private chain"),
        dict(images=["external"]),
    ],
)
async def test_chat_message_tools_thinking_and_images_are_never_published(enabled, extra):
    from app.assistant.provider import OllamaProvider, ProviderError

    payload = response_payload()
    payload["message"].update(extra)
    provider = OllamaProvider(transport=transport(lambda _: httpx.Response(200, json=payload)))
    with pytest.raises(ProviderError):
        await provider.plan_answer("Write the project.", evidence())


async def test_bounded_context_projection_rejects_reference_to_omitted_saved_fact(enabled):
    from app.assistant.provider import OllamaProvider, ProviderError

    bundle = evidence()
    original = bundle.facts[0]
    bundle.facts = [
        original.model_copy(
            update=dict(
                id=f"fact-{index}",
                label="untrusted label " * 10,
                value="saved source value " * 12,
                method="saved immutable provenance " * 8,
            )
        )
        for index in range(64)
    ]
    calls = []
    provider = OllamaProvider(
        transport=transport(
            lambda _: httpx.Response(
                200,
                json=response_payload(
                    content=json.dumps(
                        dict(intent="overview", fact_indexes=[63], limitation="none")
                    )
                ),
            ),
            calls,
        )
    )
    with pytest.raises(ProviderError) as invalid:
        await provider.plan_answer("Explain this saved source.", bundle)
    assert invalid.value.status_code == 502
    body = json.loads(next(request.content for request in calls if request.url.path == "/api/chat"))
    source = json.loads(body["messages"][-1]["content"])
    assert len(source["facts"]) < 64
    assert 63 not in {fact["index"] for fact in source["facts"]}
    assert (
        len(
            (
                "".join(message["content"] for message in body["messages"])
                + json.dumps(body["format"])
            ).encode()
        )
        <= 8192
    )


@pytest.mark.parametrize(
    "indexes",
    [[True], [False], [-1], [1], [1.0], ["0"], [None], [0, 0], list(range(13))],
    ids=[
        "true",
        "false",
        "negative",
        "outside-context",
        "float",
        "string",
        "null",
        "duplicate",
        "over-limit",
    ],
)
async def test_compact_answer_indexes_are_strict_unique_and_bound_to_visible_context(
    enabled, indexes
):
    from app.assistant.provider import OllamaProvider, ProviderError

    provider = OllamaProvider(
        transport=transport(
            lambda _: httpx.Response(
                200,
                json=response_payload(
                    content=json.dumps(
                        dict(intent="overview", fact_indexes=indexes, limitation="none")
                    )
                ),
            )
        )
    )
    with pytest.raises(ProviderError) as invalid:
        await provider.plan_answer("Read the saved fields.", evidence())
    assert invalid.value.status_code == 502


@pytest.mark.parametrize(
    "sources",
    [
        [None] * 11,
        [None] * 13,
        [True] + [None] * 11,
        [False] + [None] * 11,
        [-1] + [None] * 11,
        [1000] + [None] * 11,
        [0.0] + [None] * 11,
        ["0"] + [None] * 11,
    ],
    ids=["short", "long", "true", "false", "negative", "outside-source", "float", "string"],
)
async def test_compact_brief_sources_are_exact_fixed_length_strict_optional_indexes(
    enabled, sources
):
    from app.assistant.provider import OllamaProvider, ProviderError

    provider = OllamaProvider(
        transport=transport(
            lambda _: httpx.Response(
                200, json=response_payload(content=json.dumps(dict(field_sources=sources)))
            )
        )
    )
    with pytest.raises(ProviderError) as invalid:
        await provider.plan_brief("Name Office. Plot width 20 metres.")
    assert invalid.value.status_code == 502


@pytest.mark.parametrize(
    "extra",
    [
        dict(answer="Approved budget PKR999999999"),
        dict(value="100"),
        dict(url="http://external/private"),
        dict(tool=dict(name="save_concept")),
        dict(fields=[]),
    ],
)
async def test_compact_brief_output_cannot_supply_values_quotes_urls_or_tools(enabled, extra):
    from app.assistant.provider import OllamaProvider, ProviderError

    provider = OllamaProvider(
        transport=transport(
            lambda _: httpx.Response(
                200,
                json=response_payload(content=json.dumps(dict(field_sources=[None] * 12) | extra)),
            )
        )
    )
    with pytest.raises(ProviderError):
        await provider.plan_brief("Building dimensions undecided.")


@pytest.mark.parametrize(
    "case",
    EVALUATION["briefs"],
    ids=lambda case: case["id"],
)
async def test_compact_brief_maps_selected_literal_clauses_to_existing_public_fields(enabled, case):
    from app.assistant.briefing import validate_brief
    from app.assistant.provider import OllamaProvider

    calls = []
    selected = []

    def handler(request):
        context = json.loads(json.loads(request.content)["messages"][-1]["content"])
        original = {field["field"]: field for field in case["fields"]}
        indexes = [
            next(
                clause["index"]
                for clause in context["clauses"]
                if original[key]["quote"] in clause["text"]
            )
            if key in original
            else None
            for key in context["field_order"]
        ]
        selected.extend(indexes)
        return httpx.Response(
            200, json=response_payload(content=json.dumps(dict(field_sources=indexes)))
        )

    provider = OllamaProvider(transport=transport(handler, calls))
    plan, metadata = await provider.plan_brief(case["brief"])
    fields = {field.field: field for field in plan.fields}
    assert {key: field.value for key, field in fields.items()} == {
        field["field"]: field["value"] for field in case["fields"]
    }
    assert all(field.quote in case["brief"] for field in fields.values())
    draft = validate_brief(case["brief"], plan)
    assert draft.candidate is not None and draft.candidate.building.unit == case["expected_unit"]
    assert str(draft.candidate.building.footprint_width) == case["expected_width"]
    assert metadata.prompt_version.endswith("/2.2.0")
    assert metadata.options["selected_clause_indexes"] == selected
    assert len(metadata.options["field_order"]) == 12


@pytest.mark.parametrize(
    "brief,slot",
    [
        ("Plot width 20 metres.", 4),
        ("Storeys 2 is wrong.", 6),
        ("Building footprint width -5 metres.", 4),
        ("The budget is 20 and rooms are 10.", 4),
    ],
    ids=["plot-as-building", "rejected-storeys", "negative-width", "unrelated-number"],
)
async def test_compact_brief_wrong_role_and_rejected_clauses_do_not_create_fields(
    enabled, brief, slot
):
    from app.assistant.provider import OllamaProvider

    sources = [None] * 12
    sources[slot] = 0
    provider = OllamaProvider(
        transport=transport(
            lambda _: httpx.Response(
                200, json=response_payload(content=json.dumps(dict(field_sources=sources)))
            )
        )
    )
    from app.assistant.provider import ProviderError

    with pytest.raises(ProviderError) as invalid:
        await provider.plan_brief(brief)
    assert invalid.value.status_code == 502


async def test_compact_brief_selected_width_retains_feet_literal_and_omitted_fields_have_no_defaults(
    enabled,
):
    from app.assistant.briefing import validate_brief
    from app.assistant.provider import OllamaProvider

    sources = [None] * 12
    sources[4] = 0
    provider = OllamaProvider(
        transport=transport(
            lambda _: httpx.Response(
                200, json=response_payload(content=json.dumps(dict(field_sources=sources)))
            )
        )
    )
    plan, _ = await provider.plan_brief("Building footprint width 30 feet.")
    assert (
        len(plan.fields) == 1
        and plan.fields[0].field == "footprint_width"
        and plan.fields[0].value == "30"
    )
    draft = validate_brief("Building footprint width 30 feet.", plan)
    assert draft.candidate is None and set(draft.fields) == {"footprint_width"}
    assert "building_unit" in draft.missing_fields and "slab_thickness" not in draft.fields


@pytest.mark.parametrize(
    "brief",
    ["Name " + "x" * 257, "\n".join(f"Clause number {index}" for index in range(65))],
    ids=["long-clause", "too-many-clauses"],
)
async def test_compact_brief_clause_bounds_reject_before_any_provider_request(enabled, brief):
    from app.assistant.provider import OllamaProvider, ProviderError

    provider = OllamaProvider(
        transport=httpx.MockTransport(
            lambda _: pytest.fail("Oversized source clauses must fail before HTTP")
        )
    )
    with pytest.raises(ProviderError) as invalid:
        await provider.plan_brief(brief)
    assert invalid.value.status_code == 422


async def test_answer_format_enum_is_request_specific_and_maps_exact_selected_saved_id(enabled):
    from app.assistant.provider import OllamaProvider

    bundle = evidence()
    bundle.facts = [
        bundle.facts[0].model_copy(update=dict(id=f"saved-fact-{index}")) for index in range(3)
    ]
    captured = []

    def handler(request):
        body = json.loads(request.content)
        field = body["format"]["properties"]["fact_indexes"]
        assert field["items"] == {"enum": [0, 1, 2]} and field["maxItems"] == 12
        assert [fact["index"] for fact in json.loads(body["messages"][-1]["content"])["facts"]] == [
            0,
            1,
            2,
        ]
        captured.append(body["format"])
        return httpx.Response(
            200,
            json=response_payload(
                content=json.dumps(dict(intent="overview", fact_indexes=[2], limitation="none"))
            ),
        )

    plan, metadata = await OllamaProvider(transport=transport(handler)).plan_answer(
        "Read saved source.", bundle
    )
    assert plan.fact_ids == ["saved-fact-2"]
    assert (
        metadata.options["format_schema_hash"]
        == hashlib.sha256(
            json.dumps(captured[0], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )


async def test_empty_answer_context_disallows_all_fact_indexes_in_requested_format(enabled):
    from app.assistant.provider import OllamaProvider

    bundle = evidence()
    bundle.facts = []

    def handler(request):
        body = json.loads(request.content)
        assert body["format"]["properties"]["fact_indexes"]["maxItems"] == 0
        return httpx.Response(
            200,
            json=response_payload(
                content=json.dumps(
                    dict(intent="unsupported", fact_indexes=[], limitation="unsupported")
                )
            ),
        )

    plan, _ = await OllamaProvider(transport=transport(handler)).plan_answer(
        "Read saved source.", bundle
    )
    assert plan.fact_ids == []


async def test_brief_requested_prefix_items_allow_only_each_fields_semantic_sources_and_null(
    enabled,
):
    from app.assistant.provider import OllamaProvider

    brief = "Building name: Feet. Project name rectangular. Plot width 20 metres. Building footprint width 30 feet. Template rectangular."

    def handler(request):
        body = json.loads(request.content)
        context = json.loads(body["messages"][-1]["content"])
        field = body["format"]["properties"]["field_sources"]
        assert field["type"] == "array" and field["minItems"] == field["maxItems"] == 12
        assert "items" not in field and len(field["prefixItems"]) == 12
        assert all(
            position == {"enum": [*eligible, None]}
            for position, eligible in zip(
                field["prefixItems"], context["allowed_sources"], strict=True
            )
        )
        positions = dict(zip(context["field_order"], field["prefixItems"], strict=True))
        assert positions["template"]["enum"] == [4, None]
        assert positions["building_unit"]["enum"] == [3, None]
        assert positions["plot_unit"]["enum"] == [2, None]
        assert positions["footprint_width"]["enum"] == [3, None]
        assert positions["plot_width"]["enum"] == [2, None]
        assert positions["storeys"]["enum"] == positions["slab_thickness"]["enum"] == [None]
        return httpx.Response(
            200, json=response_payload(content=json.dumps(dict(field_sources=[None] * 12)))
        )

    plan, _ = await OllamaProvider(transport=transport(handler)).plan_brief(brief)
    assert plan.fields == []


@pytest.mark.parametrize(
    "case",
    [case for case in EVALUATION["brief_adversarial"] if case.get("compact_rejection")],
    ids=lambda case: case["id"],
)
async def test_model_semantic_source_selection_is_revalidated_independently_of_grammar(
    enabled, case
):
    from app.assistant.provider import OllamaProvider, ProviderError

    key = case["fields"][0]["field"]

    def handler(request):
        body = json.loads(request.content)
        context = json.loads(body["messages"][-1]["content"])
        position = context["field_order"].index(key)
        assert 0 not in context["allowed_sources"][position]
        assert body["format"]["properties"]["field_sources"]["prefixItems"][position] == {
            "enum": [None]
        }
        sources = [None] * 12
        sources[position] = 0  # Deliberately bypass the runtime grammar in the mock.
        return httpx.Response(
            200, json=response_payload(content=json.dumps(dict(field_sources=sources)))
        )

    provider = OllamaProvider(transport=transport(handler))
    with pytest.raises(ProviderError) as invalid:
        await provider.plan_brief(case["brief"])
    assert invalid.value.status_code == 502


@pytest.mark.parametrize(
    "label_length,value_length,question_length",
    [(1, 1, 1), (64, 64, 2000), (160, 256, 2000)],
    ids=["many-short-facts", "long-question-moderate-facts", "maximum-fields"],
)
async def test_actual_dynamic_answer_schema_and_allowed_indexes_fit_context_budget(
    enabled, label_length, value_length, question_length
):
    from app.assistant.provider import OllamaProvider

    bundle = evidence()
    original = bundle.facts[0]
    bundle.facts = [
        original.model_copy(
            update=dict(id=f"saved-{index}", label="l" * label_length, value="v" * value_length)
        )
        for index in range(64)
    ]
    contexts = []

    def handler(request):
        body = json.loads(request.content)
        assert (
            len(
                (
                    "".join(message["content"] for message in body["messages"])
                    + json.dumps(body["format"])
                ).encode()
            )
            <= 8192
        )
        context = json.loads(body["messages"][-1]["content"])
        assert context["facts"]
        assert body["format"]["properties"]["fact_indexes"]["items"] == {
            "enum": list(range(len(context["facts"])))
        }
        contexts.append(context)
        return httpx.Response(
            200,
            json=response_payload(
                content=json.dumps(dict(intent="overview", fact_indexes=[0], limitation="none"))
            ),
        )

    plan, metadata = await OllamaProvider(transport=transport(handler)).plan_answer(
        "q" * question_length, bundle
    )
    assert plan.fact_ids == ["saved-0"]
    assert metadata.options["evidence_truncated"] is (len(contexts[0]["facts"]) < 64)
    assert len(metadata.options["context_fact_ids"]) == len(contexts[0]["facts"])


async def test_large_answer_uses_cpu_budget_and_keeps_exact_saved_fact_prefix(enabled):
    from app.assistant.provider import OllamaProvider

    bundle = evidence()
    original = bundle.facts[0]
    bundle.facts = [
        original.model_copy(
            update=dict(
                id=f"saved-original-{index}",
                label=f"Saved source field {index} " + "l" * 100,
                value="v" * 256,
            )
        )
        for index in range(64)
    ]
    captured = []
    selected = []

    def handler(request):
        body = json.loads(request.content)
        combined = "".join(message["content"] for message in body["messages"]) + json.dumps(
            body["format"]
        )
        assert len(combined.encode()) <= 6144
        context = json.loads(body["messages"][-1]["content"])
        count = len(context["facts"])
        assert 1 < count < 64
        assert [fact["label"] for fact in context["facts"]] == [
            fact.label for fact in bundle.facts[:count]
        ]
        assert [fact["index"] for fact in context["facts"]] == list(range(count))
        assert body["format"]["properties"]["fact_indexes"]["items"] == {"enum": list(range(count))}
        chosen = [0, count - 1]
        selected.extend(chosen)
        captured.append(context)
        return httpx.Response(
            200,
            json=response_payload(
                content=json.dumps(dict(intent="overview", fact_indexes=chosen, limitation="none"))
            ),
        )

    plan, metadata = await OllamaProvider(transport=transport(handler)).plan_answer(
        "Summarize selected saved quantities and costs.", bundle
    )
    count = len(captured[0]["facts"])
    assert metadata.options["context_budget_bytes"] == 6144
    assert metadata.options["evidence_truncated"] is True
    assert metadata.options["context_fact_ids"] == [fact.id for fact in bundle.facts[:count]]
    assert metadata.options["selected_fact_indexes"] == selected
    assert plan.fact_ids == [bundle.facts[index].id for index in selected]


async def test_optional_ollama_still_requires_its_pinned_model_before_outbound(
    enabled, monkeypatch
):
    from app.assistant.provider import OllamaProvider, ProviderError

    monkeypatch.setattr(get_settings(), "ai_model", "gpt-5.4-mini")
    provider = OllamaProvider(
        transport=httpx.MockTransport(
            lambda _: pytest.fail("Unpinned local model cannot receive evidence")
        )
    )
    with pytest.raises(ProviderError) as failure:
        await provider.plan_answer("Explain saved source.", evidence())
    assert failure.value.status_code == 503
