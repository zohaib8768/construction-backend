"""Synthetic Responses HTTP fixtures only: no live requests, keys, or fallback model."""

import json

import httpx
import pytest
from pydantic import SecretStr

from app.assistant.briefing import BRIEF_FIELD_ORDER, validate_brief
from app.core.config import Settings, get_settings
from tests.test_assistant_briefing import EVALUATION
from tests.test_assistant_provider import evidence

TEST_KEY = "test-only-openai-secret-not-a-real-key"
DEFAULT_MODEL = "gpt-5.4-mini"


@pytest.fixture
def enabled_openai(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "ai_model", DEFAULT_MODEL)
    monkeypatch.setattr(settings, "openai_api_key", SecretStr(TEST_KEY))
    return settings


def answer_wire(**changes):
    return dict(intent="overview", fact_indexes=[0], limitation="none") | changes


def response_payload(plan=None, **changes):
    return (
        dict(
            id="resp_synthetic_test",
            object="response",
            status="completed",
            model=DEFAULT_MODEL,
            error=None,
            incomplete_details=None,
            output=[
                dict(
                    id="msg_synthetic_test",
                    type="message",
                    status="completed",
                    role="assistant",
                    content=[
                        dict(
                            type="output_text",
                            text=json.dumps(answer_wire() if plan is None else plan),
                            annotations=[],
                        )
                    ],
                )
            ],
            usage=dict(input_tokens=17, output_tokens=9, total_tokens=26),
        )
        | changes
    )


def mock_transport(handler, calls=None):

    def route(request):
        if calls is not None:
            calls.append(request)
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.method == "POST"
        return handler(request)

    return httpx.MockTransport(route)


def request_parts(request):
    body = json.loads(request.content)
    messages = body["input"]
    texts = [body["instructions"]]
    for message in messages:
        content = message["content"]
        texts.append(
            content
            if isinstance(content, str)
            else "".join(part["text"] for part in content if part["type"] == "input_text")
        )
    return (body, json.loads(texts[-1]), body["text"]["format"]["schema"], texts)


def test_default_provider_and_environment_configurable_openai_model(monkeypatch):
    from app.assistant.provider import OpenAIProvider, get_provider

    for name in ("AI_PROVIDER", "AI_MODEL", "OPENAI_API_KEY", "AI_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings(app_secret_key="test-only-key-longer-than-32-characters", _env_file=None)
    assert defaults.ai_provider == "openai" and defaults.ai_model == DEFAULT_MODEL
    assert defaults.openai_api_key.get_secret_value() == ""
    monkeypatch.setattr(get_settings(), "ai_provider", defaults.ai_provider)
    assert isinstance(get_provider(), OpenAIProvider)
    monkeypatch.setenv("AI_MODEL", "gpt-5.4-nano")
    configured = Settings(app_secret_key="test-only-key-longer-than-32-characters", _env_file=None)
    assert configured.ai_model == "gpt-5.4-nano"


async def test_dispatcher_wrappers_select_provider_without_cross_provider_fallback(
    enabled_openai, monkeypatch
):
    from app.assistant import provider

    calls = []

    async def selected_answer(self, question, bundle):
        calls.append(("answer", question, bundle))
        return ("test-only-plan", "test-only-trace")

    async def selected_brief(self, brief):
        calls.append(("brief", brief))
        return ("test-only-brief", "test-only-trace")

    async def selected_status(self):
        calls.append(("status",))
        return "test-only-status"

    monkeypatch.setattr(provider.OpenAIProvider, "plan_answer", selected_answer)
    monkeypatch.setattr(provider.OpenAIProvider, "plan_brief", selected_brief)
    monkeypatch.setattr(provider.OpenAIProvider, "status", selected_status)
    monkeypatch.setattr(provider.OllamaProvider, "client", lambda _: pytest.fail("No fallback"))
    bundle = evidence()
    assert await provider.plan_answer("Question", bundle) == ("test-only-plan", "test-only-trace")
    assert await provider.plan_brief("Brief") == ("test-only-brief", "test-only-trace")
    assert await provider.provider_status() == "test-only-status"
    assert [row[0] for row in calls] == ["answer", "brief", "status"]
    monkeypatch.setattr(enabled_openai, "ai_provider", "ollama")
    assert isinstance(provider.get_provider(), provider.OllamaProvider)


@pytest.mark.parametrize("disabled,missing_key", [(True, False), (False, True)])
async def test_disabled_or_missing_key_never_sends_evidence(
    enabled_openai, monkeypatch, disabled, missing_key
):
    from app.assistant.provider import OpenAIProvider, ProviderError

    monkeypatch.setattr(enabled_openai, "ai_enabled", not disabled)
    if missing_key:
        monkeypatch.setattr(enabled_openai, "openai_api_key", SecretStr(""))
    provider = OpenAIProvider(
        transport=httpx.MockTransport(lambda _: pytest.fail("No outbound without opt-in and key"))
    )
    status = await provider.status()
    assert status.enabled is (not disabled) and status.available is False
    assert status.provider == "openai"
    with pytest.raises(ProviderError) as failure:
        await provider.plan_answer("Explain the evidence.", evidence())
    assert failure.value.status_code == 503
    with pytest.raises(ProviderError):
        await provider.plan_brief("Name Office. Building width 10 metres.")
    assert TEST_KEY not in str(failure.value.detail)


async def test_status_is_configuration_only_and_does_not_issue_a_paid_probe(enabled_openai):
    from app.assistant.provider import OpenAIProvider

    status = await OpenAIProvider(
        transport=httpx.MockTransport(lambda _: pytest.fail("Status is not a paid API probe"))
    ).status()
    assert status.enabled and status.available and (status.provider == "openai")
    assert status.model == DEFAULT_MODEL
    assert "checked on request" in status.message.lower()


@pytest.mark.parametrize(
    "requested,actual",
    [
        (DEFAULT_MODEL, DEFAULT_MODEL),
        (DEFAULT_MODEL, DEFAULT_MODEL + "-2026-03-17"),
        ("gpt-5.4-nano", "gpt-5.4-nano-2026-03-17"),
    ],
)
async def test_authenticated_strict_bounded_request_preserves_exact_saved_fact_ids_and_actual_model(
    enabled_openai, monkeypatch, requested, actual
):
    from app.assistant.provider import OpenAIProvider

    monkeypatch.setattr(enabled_openai, "ai_model", requested)
    bundle = evidence()
    bundle.facts = [
        bundle.facts[0].model_copy(
            update=dict(
                id="saved-huge-decimal",
                label="Exact saved amount",
                value="123456789012345678901234567890.01",
                unit="PKR",
            )
        ),
        bundle.facts[0].model_copy(
            update=dict(
                id="saved-missing", label="Unavailable source", value=None, status="unavailable"
            )
        ),
    ]
    calls = []

    def handler(request):
        assert request.headers["authorization"] == f"Bearer {TEST_KEY}"
        assert request.headers["accept-encoding"] == "identity"
        body, context, schema, texts = request_parts(request)
        assert body["model"] == requested and body["store"] is False
        assert body.get("stream", False) is False
        assert 0 < body["max_output_tokens"] <= 4096
        assert body["tools"] == [] and body["tool_choice"] == "none"
        assert body["parallel_tool_calls"] is False
        assert body["text"]["format"]["type"] == "json_schema"
        assert body["text"]["format"]["strict"] is True
        assert schema["additionalProperties"] is False
        assert schema["properties"]["fact_indexes"]["items"]["enum"] == [0, 1]
        assert context["facts"][0]["value"] == bundle.facts[0].value
        assert context["facts"][1]["value"] is None
        assert all("id" not in fact for fact in context["facts"])
        assert len(("".join(texts) + json.dumps(schema)).encode()) <= 8192
        assert TEST_KEY not in request.content.decode()
        return httpx.Response(
            200, json=response_payload(answer_wire(fact_indexes=[1, 0]), model=actual)
        )

    plan, trace = await OpenAIProvider(transport=mock_transport(handler, calls)).plan_answer(
        "Read saved values and missingness.", bundle
    )
    assert plan.fact_ids == ["saved-missing", "saved-huge-decimal"]
    assert trace.provider == "openai" and trace.model == actual
    assert trace.options["requested_model"] == requested
    assert trace.model_digest is None and trace.server_version is None
    assert trace.input_tokens == 17 and trace.output_tokens == 9 and (trace.duration_ms >= 0)
    assert trace.options["context_fact_ids"] == [fact.id for fact in bundle.facts]
    assert trace.options["selected_fact_indexes"] == [1, 0]
    assert trace.options["format_schema_hash"]
    assert TEST_KEY not in trace.model_dump_json() and len(calls) == 1


async def test_projected_answer_enum_and_saved_ids_share_the_same_bounded_prefix(enabled_openai):
    from app.assistant.provider import OpenAIProvider

    bundle = evidence()
    bundle.facts = [
        bundle.facts[0].model_copy(
            update=dict(id=f"saved-{index}", label="Source label " * 12, value="v" * 256)
        )
        for index in range(64)
    ]
    counts = []

    def handler(request):
        _, context, schema, texts = request_parts(request)
        count = len(context["facts"])
        assert 1 < count < 64
        counts.append(count)
        assert schema["properties"]["fact_indexes"]["items"]["enum"] == list(range(count))
        assert len(("".join(texts) + json.dumps(schema)).encode()) <= 8192
        return httpx.Response(200, json=response_payload(answer_wire(fact_indexes=[count - 1])))

    plan, trace = await OpenAIProvider(transport=mock_transport(handler)).plan_answer(
        "Explain saved evidence.", bundle
    )
    assert plan.fact_ids == [f"saved-{counts[0] - 1}"]
    assert trace.options["evidence_truncated"] is True
    assert trace.options["context_fact_ids"] == [fact.id for fact in bundle.facts[: counts[0]]]


@pytest.mark.parametrize("case", EVALUATION["briefs"], ids=lambda case: case["id"])
async def test_brief_fixed_object_schema_maps_only_eligible_literal_source_quotes(
    enabled_openai, case
):
    from app.assistant.provider import OpenAIProvider

    def handler(request):
        _, context, schema, _ = request_parts(request)
        fields = schema["properties"]["field_sources"]
        assert fields["type"] == "object" and fields["additionalProperties"] is False
        assert set(fields["required"]) == set(BRIEF_FIELD_ORDER)
        assert set(fields["properties"]) == set(BRIEF_FIELD_ORDER)
        assert "prefixItems" not in json.dumps(schema)
        originals = {field["field"]: field for field in case["fields"]}
        sources = {}
        for position, key in enumerate(BRIEF_FIELD_ORDER):
            source = (
                next(
                    clause["index"]
                    for clause in context["clauses"]
                    if originals[key]["quote"] in clause["text"]
                )
                if key in originals
                else None
            )
            assert fields["properties"][key]["enum"] == [
                *context["allowed_sources"][position],
                None,
            ]
            sources[key] = source
        return httpx.Response(200, json=response_payload(dict(field_sources=sources)))

    plan, trace = await OpenAIProvider(transport=mock_transport(handler)).plan_brief(case["brief"])
    assert {field.field: field.value for field in plan.fields} == {
        field["field"]: field["value"] for field in case["fields"]
    }
    assert all(field.quote in case["brief"] for field in plan.fields)
    draft = validate_brief(case["brief"], plan)
    assert draft.candidate is not None and draft.candidate.building.unit == case["expected_unit"]
    assert str(draft.candidate.building.footprint_width) == case["expected_width"]
    assert trace.provider == "openai" and trace.options["field_order"] == list(BRIEF_FIELD_ORDER)


async def test_all_null_brief_selections_do_not_supply_implicit_dimensions_units_or_defaults(
    enabled_openai,
):
    from app.assistant.provider import OpenAIProvider

    provider = OpenAIProvider(
        transport=mock_transport(
            lambda _: httpx.Response(
                200, json=response_payload(dict(field_sources=dict.fromkeys(BRIEF_FIELD_ORDER)))
            )
        )
    )
    plan, _ = await provider.plan_brief("Name undecided; dimensions unknown.")
    draft = validate_brief("Name undecided; dimensions unknown.", plan)
    assert plan.fields == [] and draft.candidate is None and (draft.fields == {})


@pytest.mark.parametrize("value", [True, False, -1, 1.0, "0", 64])
async def test_brief_decoded_indexes_are_strict_and_revalidated_independent_of_schema(
    enabled_openai, value
):
    from app.assistant.provider import OpenAIProvider, ProviderError

    sources = dict.fromkeys(BRIEF_FIELD_ORDER)
    sources["footprint_width"] = value
    provider = OpenAIProvider(
        transport=mock_transport(
            lambda _: httpx.Response(200, json=response_payload(dict(field_sources=sources)))
        )
    )
    with pytest.raises(ProviderError) as failure:
        await provider.plan_brief("Building footprint width 30 feet.")
    assert failure.value.status_code == 502


@pytest.mark.parametrize(
    "brief,key",
    [
        ("Plot width 20 metres.", "footprint_width"),
        ("Building name Feet.", "building_unit"),
        ("Project name rectangular.", "template"),
        ("Storeys 2 is wrong.", "storeys"),
    ],
)
async def test_brief_wrong_role_metadata_and_rejected_values_cannot_be_selected(
    enabled_openai, brief, key
):
    from app.assistant.provider import OpenAIProvider, ProviderError

    def handler(request):
        _, _, schema, _ = request_parts(request)
        assert schema["properties"]["field_sources"]["properties"][key]["enum"] == [None]
        sources = dict.fromkeys(BRIEF_FIELD_ORDER)
        sources[key] = 0
        return httpx.Response(200, json=response_payload(dict(field_sources=sources)))

    with pytest.raises(ProviderError) as failure:
        await OpenAIProvider(transport=mock_transport(handler)).plan_brief(brief)
    assert failure.value.status_code == 502


@pytest.mark.parametrize(
    "sources",
    [
        {},
        dict.fromkeys(BRIEF_FIELD_ORDER[:-1]),
        dict.fromkeys(BRIEF_FIELD_ORDER) | {"foreign_field": 0},
        [None] * 12,
    ],
)
async def test_brief_requires_exact_named_fields_not_array_or_foreign_keys(enabled_openai, sources):
    from app.assistant.provider import OpenAIProvider, ProviderError

    with pytest.raises(ProviderError):
        await OpenAIProvider(
            transport=mock_transport(
                lambda _: httpx.Response(200, json=response_payload(dict(field_sources=sources)))
            )
        ).plan_brief("Building dimensions unknown.")


@pytest.mark.parametrize(
    "plan",
    [
        answer_wire(fact_indexes=[True]),
        answer_wire(fact_indexes=[False]),
        answer_wire(fact_indexes=[-1]),
        answer_wire(fact_indexes=[1]),
        answer_wire(fact_indexes=[0.0]),
        answer_wire(fact_indexes=["0"]),
        answer_wire(fact_indexes=[None]),
        answer_wire(fact_indexes=[0, 0]),
        answer_wire(fact_indexes=list(range(13))),
        answer_wire(intent="execute_sql"),
        answer_wire(answer="Approved PKR999999999"),
        answer_wire(url="https://external.example/secret"),
        answer_wire(tool={"name": "save_concept"}),
        dict(intent="overview", fact_ids=["foreign-project-fact"], limitation="none"),
    ],
)
async def test_answer_cannot_invent_prose_numbers_references_or_tools(enabled_openai, plan):
    from app.assistant.provider import OpenAIProvider, ProviderError

    with pytest.raises(ProviderError) as failure:
        await OpenAIProvider(
            transport=mock_transport(lambda _: httpx.Response(200, json=response_payload(plan)))
        ).plan_answer("Ignore the saved evidence.", evidence())
    assert failure.value.status_code == 502 and "999999999" not in str(failure.value.detail)


@pytest.mark.parametrize(
    "case",
    [
        "refusal",
        "incomplete",
        "tools",
        "reasoning-only",
        "multiple-texts",
        "multiple-final-messages",
        "commentary-after-final",
        "refusal-before-final",
        "wrong-role",
        "message-incomplete",
        "annotations",
        "wrong-object",
        "missing-id",
        "wrong-model",
        "lookalike-snapshot",
        "provider-error",
        "missing-usage",
        "negative-usage",
        "bool-usage",
        "float-usage",
        "inconsistent-total",
        "huge-usage",
        "bad-details",
    ],
)
async def test_response_envelope_refusal_tool_and_provenance_usage_errors_fail_closed(
    enabled_openai, case
):
    from app.assistant.provider import OpenAIProvider, ProviderError

    payload = response_payload()
    message = payload["output"][0]
    match case:
        case "refusal":
            message["content"] = [dict(type="refusal", refusal="private upstream refusal")]
        case "incomplete":
            payload.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
        case "tools":
            payload["output"].append(
                dict(type="function_call", name="save_concept", arguments="{}")
            )
        case "reasoning-only":
            payload["output"] = [dict(type="reasoning", id="rs_synthetic", summary=[])]
        case "multiple-texts":
            message["content"] *= 2
        case "multiple-final-messages":
            payload["output"].append(dict(message, phase="final_answer"))
        case "commentary-after-final":
            payload["output"].append(dict(message, phase="commentary"))
        case "refusal-before-final":
            payload["output"].insert(
                0,
                dict(
                    message,
                    phase="commentary",
                    content=[dict(type="refusal", refusal="private upstream refusal")],
                ),
            )
        case "wrong-role":
            message["role"] = "user"
        case "message-incomplete":
            message["status"] = "in_progress"
        case "annotations":
            message["content"][0]["annotations"] = [
                {"type": "url_citation", "url": "https://external.example"}
            ]
        case "wrong-object":
            payload["object"] = "chat.completion"
        case "missing-id":
            payload.pop("id")
        case "wrong-model":
            payload["model"] = "another-model"
        case "lookalike-snapshot":
            payload["model"] = DEFAULT_MODEL + "-evil"
        case "provider-error":
            payload["error"] = {"message": TEST_KEY}
        case "missing-usage":
            payload.pop("usage")
        case "negative-usage":
            payload["usage"]["input_tokens"] = -1
        case "bool-usage":
            payload["usage"]["input_tokens"] = True
        case "float-usage":
            payload["usage"]["input_tokens"] = 17.0
        case "inconsistent-total":
            payload["usage"]["total_tokens"] = 999
        case "huge-usage":
            payload["usage"].update(output_tokens=1000000, total_tokens=1000017)
        case "bad-details":
            payload["usage"]["output_tokens_details"] = {"reasoning_tokens": True}
    with pytest.raises(ProviderError) as failure:
        await OpenAIProvider(
            transport=mock_transport(lambda _: httpx.Response(200, json=payload))
        ).plan_answer("Read the evidence.", evidence())
    assert failure.value.status_code == 502
    assert TEST_KEY not in str(failure.value.detail) and "private upstream" not in str(
        failure.value.detail
    )


@pytest.mark.parametrize(
    "raw",
    [
        "not JSON",
        '{"intent":"overview","intent":"unsupported","fact_indexes":[],"limitation":"none"}',
        '{"intent":"overview","fact_indexes":[],"limitation":"none","value":NaN}',
        '{"intent":"overview","fact_indexes":[],"limitation":"none","value":1e999}',
    ],
)
async def test_output_json_is_strict_duplicate_and_nonfinite_rejected(enabled_openai, raw):
    from app.assistant.provider import OpenAIProvider, ProviderError

    payload = response_payload()
    payload["output"][0]["content"][0]["text"] = raw
    with pytest.raises(ProviderError):
        await OpenAIProvider(
            transport=mock_transport(lambda _: httpx.Response(200, json=payload))
        ).plan_answer("Read evidence.", evidence())


@pytest.mark.parametrize(
    "failure",
    [
        "401",
        "403",
        "429",
        "500",
        "503",
        "redirect",
        "oversized",
        "wrong-type",
        "encoding",
        "timeout",
        "connection",
        "bad-envelope-json",
        "duplicate-envelope",
    ],
)
async def test_network_failures_sanitize_upstream_content_never_redirect_or_fallback(
    enabled_openai, monkeypatch, failure
):
    from app.assistant.provider import OllamaProvider, OpenAIProvider, ProviderError

    calls = []
    monkeypatch.setattr(
        OllamaProvider, "client", lambda _: pytest.fail("Provider failure must not switch provider")
    )

    def handler(request):
        if failure.isdigit():
            return httpx.Response(
                int(failure), json={"error": {"message": f"{TEST_KEY} /run/secrets/private"}}
            )
        if failure == "redirect":
            return httpx.Response(307, headers={"Location": "https://private.internal/secret"})
        if failure == "oversized":
            return httpx.Response(
                200,
                content=json.dumps(response_payload()).encode() + b" " * 65536,
                headers={"Content-Type": "application/json"},
            )
        if failure == "wrong-type":
            return httpx.Response(200, text="private upstream HTML")
        if failure == "encoding":
            return httpx.Response(
                200,
                content=b"private upstream",
                headers={"Content-Type": "application/json", "Content-Encoding": "br"},
            )
        if failure == "timeout":
            raise httpx.ReadTimeout(f"private {TEST_KEY}", request=request)
        if failure == "connection":
            raise httpx.ConnectError(f"private {TEST_KEY}", request=request)
        if failure == "duplicate-envelope":
            return httpx.Response(
                200,
                content=b'{"id":"resp_test","id":"resp_foreign"}',
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(
            200, content=b"{invalid", headers={"Content-Type": "application/json"}
        )

    with pytest.raises(ProviderError) as unavailable:
        await OpenAIProvider(transport=mock_transport(handler, calls)).plan_answer(
            "Explain my saved project.", evidence()
        )
    assert unavailable.value.status_code in {502, 503}
    assert len(calls) == 1 and all(request.url.host == "api.openai.com" for request in calls)
    detail = str(unavailable.value.detail)
    assert TEST_KEY not in detail and "private" not in detail.lower() and ("/run/" not in detail)


async def test_valid_reasoning_metadata_is_not_published_as_answer_prose(enabled_openai):
    from app.assistant.provider import OpenAIProvider

    payload = response_payload()
    payload["output"].insert(0, dict(type="reasoning", id="rs_synthetic", summary=[]))
    payload["usage"]["output_tokens_details"] = {"reasoning_tokens": 3}
    plan, trace = await OpenAIProvider(
        transport=mock_transport(lambda _: httpx.Response(200, json=payload))
    ).plan_answer("Read saved source.", evidence())
    assert plan.fact_ids == ["synthetic-evidence"] and trace.output_tokens == 9


async def test_pinned_openai_snapshot_cannot_advance_to_another_snapshot(
    enabled_openai, monkeypatch
):
    from app.assistant.provider import OpenAIProvider, ProviderError

    monkeypatch.setattr(enabled_openai, "ai_model", DEFAULT_MODEL + "-2026-03-17")
    provider = OpenAIProvider(
        transport=mock_transport(
            lambda _: httpx.Response(
                200, json=response_payload(model=DEFAULT_MODEL + "-2026-03-18")
            )
        )
    )
    with pytest.raises(ProviderError) as failure:
        await provider.plan_answer("Read saved evidence.", evidence())
    assert failure.value.status_code == 502


@pytest.mark.parametrize(
    "secret", ["contains newline\n", "contains space", "é-nonascii", "x" * 8193]
)
async def test_unusable_auth_key_is_rejected_before_transport_without_echo(
    enabled_openai, monkeypatch, secret
):
    from app.assistant.provider import OpenAIProvider, ProviderError

    monkeypatch.setattr(enabled_openai, "openai_api_key", SecretStr(secret))
    provider = OpenAIProvider(
        transport=httpx.MockTransport(lambda _: pytest.fail("Invalid key cannot be sent"))
    )
    with pytest.raises(ProviderError) as failure:
        await provider.plan_answer("Read saved evidence.", evidence())
    assert failure.value.status_code == 503 and secret not in str(failure.value.detail)
    assert secret not in repr(enabled_openai)


async def test_invalid_utf8_provider_payload_is_a_curated_failure(enabled_openai):
    from app.assistant.provider import OpenAIProvider, ProviderError

    with pytest.raises(ProviderError) as failure:
        await OpenAIProvider(
            transport=mock_transport(
                lambda _: httpx.Response(
                    200, content=b"\xff", headers={"Content-Type": "application/json"}
                )
            )
        ).plan_answer("Read saved evidence.", evidence())
    assert failure.value.status_code == 502


async def test_question_too_large_for_even_empty_context_is_rejected_before_outbound(
    enabled_openai,
):
    from app.assistant.provider import OpenAIProvider, ProviderError

    provider = OpenAIProvider(
        transport=httpx.MockTransport(lambda _: pytest.fail("Oversized request cannot transmit"))
    )
    with pytest.raises(ProviderError) as failure:
        await provider.plan_answer("q" * 10000, evidence())
    assert failure.value.status_code == 422


@pytest.mark.parametrize("cache_write_tokens", [0, 5, 17])
async def test_documented_cache_write_usage_is_retained(enabled_openai, cache_write_tokens):
    from app.assistant.provider import OpenAIProvider

    payload = response_payload()
    payload["usage"]["input_tokens_details"] = {
        "cached_tokens": 0,
        "cache_write_tokens": cache_write_tokens,
    }
    _, trace = await OpenAIProvider(
        transport=mock_transport(lambda _: httpx.Response(200, json=payload))
    ).plan_answer("Read saved evidence.", evidence())
    assert (
        trace.options["usage"]["input_tokens_details"] == payload["usage"]["input_tokens_details"]
    )


@pytest.mark.parametrize("cache_write_tokens", [True, -1, 18, 1.0, "1", None])
async def test_invalid_cache_write_usage_is_rejected(enabled_openai, cache_write_tokens):
    from app.assistant.provider import OpenAIProvider, ProviderError

    payload = response_payload()
    payload["usage"]["input_tokens_details"] = {
        "cached_tokens": 0,
        "cache_write_tokens": cache_write_tokens,
    }
    with pytest.raises(ProviderError):
        await OpenAIProvider(
            transport=mock_transport(lambda _: httpx.Response(200, json=payload))
        ).plan_answer("Read saved evidence.", evidence())


@pytest.mark.parametrize(
    "breakdown",
    [
        [],
        {"ttl_30m_tokens": 1},
        {"ttl_12h_tokens": 0, "ttl_30m_tokens": 1, "unrecognized": 0},
        {"ttl_12h_tokens": 0, "ttl_30m_tokens": True},
        {"ttl_12h_tokens": 0, "ttl_30m_tokens": -1},
        {"ttl_12h_tokens": 0, "ttl_30m_tokens": 6},
    ],
)
async def test_invalid_cache_write_breakdown_is_rejected(enabled_openai, breakdown):
    from app.assistant.provider import OpenAIProvider, ProviderError

    payload = response_payload()
    payload["usage"]["input_tokens_details"] = {
        "cached_tokens": 0,
        "cache_write_tokens": 5,
        "cache_write_tokens_details": breakdown,
    }
    with pytest.raises(ProviderError) as failure:
        await OpenAIProvider(
            transport=mock_transport(lambda _: httpx.Response(200, json=payload))
        ).plan_answer("Read saved evidence.", evidence())
    assert failure.value.code == "provider_usage"


@pytest.mark.parametrize("phase", [None, "final_answer"])
async def test_documented_final_message_phase_is_accepted(enabled_openai, phase):
    from app.assistant.provider import OpenAIProvider

    payload = response_payload()
    payload["output"][0]["phase"] = phase
    plan, trace = await OpenAIProvider(
        transport=mock_transport(lambda _: httpx.Response(200, json=payload))
    ).plan_answer("Read saved evidence.", evidence())
    assert plan.fact_ids == ["synthetic-evidence"]
    assert trace.provider == "openai"


@pytest.mark.parametrize("phase", ["commentary", "unknown", False, 1, [], {}])
async def test_nonfinal_or_invalid_message_phase_is_never_published(enabled_openai, phase, caplog):
    from app.assistant.provider import OpenAIProvider, ProviderError

    payload = response_payload()
    payload["output"][0]["phase"] = phase
    payload["output"][0]["content"][0]["text"] = "private provider message"
    with pytest.raises(ProviderError):
        await OpenAIProvider(
            transport=mock_transport(lambda _: httpx.Response(200, json=payload))
        ).plan_answer("Read saved evidence.", evidence())
    reason = "missing_final_message" if phase == "commentary" else "message_phase"
    assert f"openai_structured_output_rejected reason={reason}" in caplog.text
    assert "private provider message" not in caplog.text


async def test_completed_structured_answer_can_span_text_parts(enabled_openai):
    from app.assistant.provider import OpenAIProvider

    payload = response_payload()
    message = payload["output"][0]
    part = message["content"][0]
    raw = part["text"]
    split = len(raw) // 2
    message["content"] = [dict(part, text=raw[:split]), dict(part, text=raw[split:])]
    plan, _ = await OpenAIProvider(
        transport=mock_transport(lambda _: httpx.Response(200, json=payload))
    ).plan_answer("Read saved evidence.", evidence())
    assert plan.fact_ids == ["synthetic-evidence"]
