"""Responses API client: parsing, retries and error mapping (mocked HTTP only)."""

import json
import time

import httpx
import pytest

from app.agent import model
from app.assistant.provider import ProviderError
from app.core.config import get_settings


@pytest.fixture
def configured(monkeypatch):
    from pydantic import SecretStr

    settings = get_settings()
    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", SecretStr("sk-test-key"))
    monkeypatch.setattr(model, "_retry_after", lambda response, attempt: 0.0)
    return settings


RESPONSE = {
    "id": "resp_1",
    "object": "response",
    "model": "gpt-test-2026-01-01",
    "status": "completed",
    "output": [
        {
            "type": "reasoning",
            "id": "rs_1",
            "summary": [],
            "encrypted_content": "abc",
            "status": None,
        },
        {
            "type": "message",
            "id": "msg_1",
            "role": "assistant",
            "status": "completed",
            "phase": "commentary",
            "content": [{"type": "output_text", "text": "Checking.", "annotations": []}],
        },
        {
            "type": "function_call",
            "id": "fc_1",
            "call_id": "call_1",
            "name": "list_projects",
            "arguments": '{"limit": 5}',
            "status": "completed",
        },
    ],
    "usage": {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150, "new_field": 1},
    "some_future_field": {"anything": True},
}


async def call(transport, **kwargs):
    return await model.respond(
        "instructions",
        [{"role": "user", "content": "hi"}],
        [{"type": "function", "name": "list_projects", "parameters": {"type": "object"}}],
        deadline=time.monotonic() + 30,
        transport=transport,
        **kwargs,
    )


async def test_parses_calls_reasoning_and_text_and_ignores_unknown_fields(configured):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=RESPONSE)

    turn = await call(httpx.MockTransport(handler))
    assert [(c.call_id, c.name, c.arguments) for c in turn.calls] == [
        ("call_1", "list_projects", '{"limit": 5}')
    ]
    assert turn.text == "Checking."
    assert turn.replay[0] == {
        "type": "reasoning",
        "id": "rs_1",
        "summary": [],
        "encrypted_content": "abc",
    }
    assert turn.replay[1] == {"role": "assistant", "content": "Checking."}
    body = sent[0]
    assert body["store"] is False and body["tool_choice"] == "auto"
    assert body["parallel_tool_calls"] is True
    assert body["include"] == ["reasoning.encrypted_content"]
    assert body["reasoning"] == {"effort": configured.agent_reasoning_effort}
    assert "prompt_cache_key" not in body


async def test_sends_cache_key_and_reports_cached_tokens(configured):
    sent = []
    usage = {"input_tokens": 9000, "input_tokens_details": {"cached_tokens": 8192}}

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={**RESPONSE, "usage": usage})

    turn = await call(httpx.MockTransport(handler), cache_key="conversation-1")
    assert sent[0]["prompt_cache_key"] == "conversation-1"
    assert model.cached_tokens(turn.usage) == 8192
    assert model.cached_tokens({}) == 0


async def test_retries_rate_limits_and_server_errors(configured):
    statuses = [429, 503, 200]

    def handler(request):
        status = statuses.pop(0)
        return httpx.Response(status, json=RESPONSE if status == 200 else {"error": {"code": "x"}})

    turn = await call(httpx.MockTransport(handler))
    assert turn.calls and statuses == []


async def test_retries_connection_errors(configured):
    attempts = []

    def handler(request):
        attempts.append(1)
        if len(attempts) < 3:
            raise httpx.ConnectError("boom")
        return httpx.Response(200, json=RESPONSE)

    assert (await call(httpx.MockTransport(handler))).calls
    assert len(attempts) == 3


@pytest.mark.parametrize(
    ("status", "error", "code"),
    [
        (401, {"code": "invalid_api_key"}, "provider_auth"),
        (404, {"code": "model_not_found"}, "provider_model"),
        (429, {"code": "insufficient_quota"}, "provider_quota"),
        (429, {"code": "credit_balance_exhausted"}, "provider_quota"),
        (429, {"code": "billing_hard_limit_reached"}, "provider_quota"),
        (400, {"code": "context_length_exceeded"}, "context_limit"),
        (400, {"code": "invalid_value", "message": "bad tool schema"}, "provider_request"),
    ],
)
async def test_maps_non_retryable_errors(configured, status, error, code):
    attempts = []

    def handler(request):
        attempts.append(1)
        return httpx.Response(status, json={"error": error})

    with pytest.raises(ProviderError) as raised:
        await call(httpx.MockTransport(handler))
    assert raised.value.code == code
    assert len(attempts) == 1


async def test_persistent_rate_limit_reports_429(configured):
    def handler(request):
        return httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}})

    with pytest.raises(ProviderError) as raised:
        await call(httpx.MockTransport(handler))
    assert raised.value.status_code == 429


async def test_incomplete_response_keeps_partial_text(configured):
    data = {
        **RESPONSE,
        "status": "incomplete",
        "incomplete_details": {"reason": "max_output_tokens"},
        "output": [RESPONSE["output"][1]],
    }
    turn = await call(httpx.MockTransport(lambda request: httpx.Response(200, json=data)))
    assert turn.incomplete_reason == "max_output_tokens" and turn.text == "Checking."


async def test_requires_openai_and_key(monkeypatch, configured):
    monkeypatch.setattr(configured, "ai_provider", "ollama")
    with pytest.raises(ProviderError) as raised:
        await call(httpx.MockTransport(lambda request: httpx.Response(200, json=RESPONSE)))
    assert raised.value.code == "provider_configuration"


def sse_body(*events):
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    ).encode()


async def test_streams_text_deltas_and_parses_the_final_response(configured):
    sent, emitted = [], []

    def handler(request):
        sent.append(json.loads(request.content))
        body = sse_body(
            {"type": "response.created", "response": {"id": "resp_1"}},
            {"type": "response.output_item.added", "item": {"type": "message"}},
            {"type": "response.output_text.delta", "delta": "Check"},
            {"type": "response.output_text.delta", "delta": "ing."},
            {
                "type": "response.output_item.added",
                "item": {"type": "function_call", "name": "list_projects"},
            },
            {"type": "response.completed", "response": RESPONSE},
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    turn = await call(
        httpx.MockTransport(handler), emit=lambda kind, value: emitted.append((kind, value))
    )
    assert sent[0]["stream"] is True
    assert emitted == [("text", "Check"), ("text", "ing."), ("call", "list_projects")]
    assert turn.text == "Checking." and turn.calls[0].name == "list_projects"


async def test_a_broken_stream_is_retried_and_its_partial_text_discarded(configured):
    emitted, attempts = [], []

    def handler(request):
        attempts.append(1)
        if len(attempts) == 1:
            body = sse_body(
                {"type": "response.output_text.delta", "delta": "Half"},
                {"type": "error", "error": {"message": "server_error"}},
            )
        else:
            body = sse_body(
                {"type": "response.output_text.delta", "delta": "Checking."},
                {"type": "response.completed", "response": RESPONSE},
            )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    turn = await call(
        httpx.MockTransport(handler), emit=lambda kind, value: emitted.append((kind, value))
    )
    assert emitted == [("text", "Half"), ("reset", None), ("text", "Checking.")]
    assert turn.text == "Checking." and len(attempts) == 2


async def test_streamed_errors_before_output_use_the_normal_error_mapping(configured):
    def handler(request):
        return httpx.Response(429, json={"error": {"code": "credit_balance_exhausted"}})

    with pytest.raises(ProviderError) as raised:
        await call(httpx.MockTransport(handler), emit=lambda kind, value: None)
    assert raised.value.code == "provider_quota"


async def test_web_search_calls_are_replayed_and_citations_returned(configured):
    response = {
        **RESPONSE,
        "output": [
            RESPONSE["output"][0],
            {
                "type": "web_search_call",
                "id": "ws_1",
                "status": "completed",
                "action": {"type": "search", "query": "cement price Lahore"},
            },
            {
                "type": "message",
                "id": "msg_2",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": "About PKR 1,450 per bag.",
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url": "https://example.com/cement",
                                "title": "Cement rates",
                                "start_index": 0,
                                "end_index": 5,
                            },
                            {"type": "url_citation", "url": "javascript:alert(1)"},
                            {"type": "url_citation", "url": "https://example.com/cement"},
                        ],
                    }
                ],
            },
        ],
    }

    def handler(request):
        return httpx.Response(200, json=response)

    turn = await call(httpx.MockTransport(handler))
    assert turn.searches == ["cement price Lahore"]
    assert turn.sources == [{"url": "https://example.com/cement", "title": "Cement rates"}]
    # The search call stays between the reasoning that requested it and the answer.
    assert [item.get("type") or item.get("role") for item in turn.replay] == [
        "reasoning",
        "web_search_call",
        "assistant",
    ]
