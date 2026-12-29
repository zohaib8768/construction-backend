"""OpenAI Responses API client for the agent's native tool-calling loop.

Production behaviour:
* Retries transient failures (connect errors, 408/409/429/5xx) with exponential
  backoff and jitter, honouring Retry-After, within the caller's deadline.
* Parses only the fields it consumes, so additive API changes never break turns.
* Stateless (store=false): reasoning items are requested with encrypted content
  and replayed by the caller, so multi-step tool use keeps the model's reasoning.
* Optional streaming (server-sent events): text deltas and progress are passed to
  an emit callback as they arrive; the final response is parsed exactly as without
  streaming. A retry after partial output emits "reset" so the client discards it.
* Hosted web search: its calls are replayed and its URL citations returned as sources.
"""

import asyncio
import json
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from app.assistant.provider import OPENAI_ENDPOINT, ProviderError
from app.core.config import get_settings

logger = logging.getLogger("agent.model")
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4
# Billing problems come back as 429 but never clear on retry.
QUOTA_CODES = frozenset(
    {
        "insufficient_quota",
        "credit_balance_exhausted",
        "billing_hard_limit_reached",
        "billing_not_active",
    }
)
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


@dataclass
class FunctionCall:
    call_id: str
    name: str
    arguments: str


@dataclass
class ModelTurn:
    response_id: str | None
    model: str | None
    status: str
    text: str
    calls: list[FunctionCall]
    # Non-call output items (reasoning, assistant messages) to replay verbatim.
    replay: list[dict]
    usage: dict = field(default_factory=dict)
    incomplete_reason: str | None = None
    duration_ms: int = 0
    # Web pages cited in the answer ({"url", "title"}) and the searches run.
    sources: list[dict] = field(default_factory=list)
    searches: list[str] = field(default_factory=list)


Emit = Callable[[str, object], None]


def configured_model() -> str:
    settings = get_settings()
    return settings.agent_model or settings.ai_model


def _api_key() -> str:
    settings = get_settings()
    if not settings.ai_enabled:
        raise ProviderError("provider_disabled", "AI is disabled for this deployment.", 503)
    if settings.ai_provider != "openai":
        raise ProviderError(
            "provider_configuration",
            "The project agent needs a tool-calling provider. Set AI_PROVIDER=openai.",
            503,
        )
    key = settings.openai_api_key.get_secret_value()
    if not key or len(key) > 8192 or not all(33 <= ord(c) <= 126 for c in key):
        raise ProviderError(
            "provider_configuration", "OpenAI is not configured with a valid API key.", 503
        )
    return key


def _retry_after(response: httpx.Response | None, attempt: int) -> float:
    if response is not None:
        for header in ("retry-after-ms", "retry-after"):
            value = response.headers.get(header)
            if value:
                try:
                    seconds = float(value) / (1000 if header.endswith("ms") else 1)
                    return max(0.0, min(seconds, 20.0))
                except ValueError:
                    pass
    return min(16.0, 0.5 * 2**attempt) * (0.5 + random.random())


def _error_detail(response: httpx.Response) -> tuple[str, str]:
    try:
        error = response.json().get("error") or {}
        return str(error.get("code") or error.get("type") or ""), str(error.get("message") or "")
    except ValueError:
        return "", ""


def _check_error(response: httpx.Response) -> tuple[str, str]:
    """Raise for permanent failures; return the retryable error otherwise."""
    code, message = _error_detail(response)
    logger.warning(
        "agent_model_error status=%s code=%s message=%s",
        response.status_code,
        code,
        message[:300],
    )
    status = response.status_code
    if status == 401:
        raise ProviderError("provider_auth", "OpenAI rejected the configured API key.", 503)
    if status == 403:
        raise ProviderError(
            "provider_access", "The OpenAI key cannot access the configured model.", 503
        )
    if status == 404:
        raise ProviderError(
            "provider_model",
            f"OpenAI model {configured_model()!r} is not available to this key.",
            503,
        )
    if code in QUOTA_CODES:
        raise ProviderError(
            "provider_quota",
            "The AI service is out of OpenAI credits or quota. An administrator needs to add "
            "credits in the OpenAI billing settings; then retry.",
            503,
        )
    if status == 400:
        if code == "context_length_exceeded":
            raise ProviderError(
                "context_limit",
                "This conversation is too long for the model. Start a new chat.",
                422,
            )
        raise ProviderError(
            "provider_request",
            "The AI request was rejected" + (f": {message[:200]}" if message else "."),
            502,
        )
    if status not in RETRY_STATUS:
        raise ProviderError("provider_unavailable", f"OpenAI returned HTTP {status}.", 503)
    return "provider_unavailable", f"HTTP {status}"


def _sources(content: list) -> list[dict]:
    found = []
    for part in content:
        for note in (part.get("annotations") or []) if isinstance(part, dict) else []:
            url = note.get("url") if isinstance(note, dict) else None
            if (
                note.get("type") == "url_citation"
                and isinstance(url, str)
                and url.startswith(("https://", "http://"))
            ):
                found.append({"url": url, "title": str(note.get("title") or url)[:300]})
    return found


def _parse(data: dict, started: float) -> ModelTurn:
    calls, replay, texts, sources, searches = [], [], [], [], []
    for item in data.get("output") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "function_call":
            calls.append(
                FunctionCall(
                    call_id=str(item.get("call_id")),
                    name=str(item.get("name")),
                    arguments=item.get("arguments") or "{}",
                )
            )
        elif kind == "reasoning":
            replay.append(
                {
                    key: item[key]
                    for key in ("type", "id", "summary", "encrypted_content")
                    if key in item
                }
            )
        elif kind == "web_search_call":
            # Replayed so the reasoning that led to it keeps its following item.
            replay.append(
                {key: item[key] for key in ("type", "id", "status", "action") if key in item}
            )
            action = item.get("action") or {}
            query = action.get("query") if isinstance(action, dict) else None
            if isinstance(query, str) and query:
                searches.append(query[:300])
        elif kind == "message":
            parts = []
            content = item.get("content") or []
            for part in content:
                if part.get("type") == "output_text":
                    parts.append(part.get("text", ""))
                elif part.get("type") == "refusal":
                    parts.append(part.get("refusal", ""))
            text = "".join(parts)
            texts.append(text)
            sources.extend(_sources(content))
            replay.append({"role": "assistant", "content": text})
    incomplete = (data.get("incomplete_details") or {}).get("reason")
    unique: dict[str, dict] = {}
    for source in sources:  # The first citation of a page carries its title.
        unique.setdefault(source["url"], source)
    return ModelTurn(
        response_id=data.get("id"),
        model=data.get("model"),
        status=str(data.get("status")),
        text="\n\n".join(t for t in texts if t.strip()).strip(),
        calls=calls,
        replay=replay,
        usage=data.get("usage") or {},
        incomplete_reason=incomplete,
        duration_ms=int((time.monotonic() - started) * 1000),
        sources=list(unique.values()),
        searches=searches,
    )


def _log_turn(turn: ModelTurn, attempt: int) -> ModelTurn:
    logger.info(
        "agent_model_call model=%s status=%s calls=%d searches=%d input_tokens=%s "
        "cached_tokens=%s output_tokens=%s ms=%d attempt=%d",
        turn.model,
        turn.status,
        len(turn.calls),
        len(turn.searches),
        turn.usage.get("input_tokens"),
        cached_tokens(turn.usage),
        turn.usage.get("output_tokens"),
        turn.duration_ms,
        attempt + 1,
    )
    return turn


class _StreamBroken(Exception):
    """The event stream ended or failed before a final response arrived."""


async def _read_stream(response: httpx.Response, emit: Emit, started: float) -> ModelTurn:
    size = 0
    data_lines: list[str] = []
    async for line in response.aiter_lines():
        size += len(line) + 1
        if size > MAX_RESPONSE_BYTES:
            raise ProviderError("provider_response", "The AI response exceeded its size limit.")
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
            continue
        if line or not data_lines:
            continue  # "event:" lines and keep-alives; the JSON carries its own type.
        raw, data_lines = "\n".join(data_lines), []
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        kind = event.get("type") if isinstance(event, dict) else None
        if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
            emit("text", event["delta"])
        elif kind in ("response.web_search_call.in_progress", "response.web_search_call.searching"):
            emit("search", None)
        elif kind == "response.output_item.added":
            item = event.get("item") or {}
            if item.get("type") == "function_call":
                emit("call", item.get("name"))
        elif kind in ("response.completed", "response.incomplete"):
            final = event.get("response")
            if isinstance(final, dict):
                return _parse(final, started)
        elif kind in ("response.failed", "error"):
            error = (event.get("response") or {}).get("error") or event.get("error") or event
            message = str(error.get("message") or "") if isinstance(error, dict) else ""
            logger.warning("agent_model_stream_error type=%s message=%s", kind, message[:300])
            raise _StreamBroken(message)
    raise _StreamBroken("stream ended before the response completed")


async def respond(
    instructions: str,
    items: list[dict],
    tools: list[dict],
    *,
    deadline: float,
    tool_choice: str = "auto",
    cache_key: str | None = None,
    emit: Emit | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ModelTurn:
    """One model step. With emit, streams text deltas and progress as they arrive."""
    settings = get_settings()
    key = _api_key()
    payload = {
        "model": configured_model(),
        "instructions": instructions,
        "input": items,
        "tools": tools,
        "tool_choice": tool_choice if tools else "none",
        "parallel_tool_calls": True,
        "store": False,
        "max_output_tokens": settings.agent_max_output_tokens,
    }
    if cache_key:
        # Routes a conversation's calls to the same prompt cache: the long, stable prefix
        # (instructions, tools, earlier history) is then billed and processed as cached.
        payload["prompt_cache_key"] = cache_key
    if settings.agent_reasoning_effort != "off":
        payload["reasoning"] = {"effort": settings.agent_reasoning_effort}
        payload["include"] = ["reasoning.encrypted_content"]
    if emit is not None:
        payload["stream"] = True
    started = time.monotonic()
    last_error = None
    emitted = False

    def tracked(kind, value):
        nonlocal emitted
        emitted = emitted or kind == "text"
        emit(kind, value)

    async with httpx.AsyncClient(
        base_url=OPENAI_ENDPOINT,
        trust_env=False,
        follow_redirects=False,
        transport=transport,
        timeout=httpx.Timeout(90, connect=8, pool=8),
    ) as client:
        for attempt in range(MAX_ATTEMPTS):
            remaining = deadline - time.monotonic()
            if remaining <= 2:
                break
            response = None
            if emitted:
                emit("reset", None)  # Discard partial text from the failed attempt.
                emitted = False
            try:
                async with asyncio.timeout(remaining):
                    if emit is None:
                        response = await client.post(
                            "/v1/responses",
                            json=payload,
                            headers={"Authorization": "Bearer " + key},
                        )
                        if response.status_code == 200:
                            if len(response.content) > MAX_RESPONSE_BYTES:
                                raise ProviderError(
                                    "provider_response",
                                    "The AI response exceeded its size limit.",
                                )
                            try:
                                data = response.json()
                            except ValueError:
                                data = None
                            if isinstance(data, dict):
                                return _log_turn(_parse(data, started), attempt)
                            last_error = ("provider_response", "invalid envelope")
                        else:
                            last_error = _check_error(response)
                    else:
                        async with client.stream(
                            "POST",
                            "/v1/responses",
                            json=payload,
                            headers={
                                "Authorization": "Bearer " + key,
                                "Accept": "text/event-stream",
                            },
                        ) as response:
                            if response.status_code == 200:
                                turn = await _read_stream(response, tracked, started)
                                return _log_turn(turn, attempt)
                            await response.aread()
                            last_error = _check_error(response)
            except TimeoutError:
                raise ProviderError(
                    "provider_timeout", "The AI model did not respond in time.", 503
                ) from None
            except httpx.HTTPError as exc:
                last_error = ("provider_connection", type(exc).__name__)
            except _StreamBroken as exc:
                last_error = ("provider_unavailable", str(exc)[:200] or "stream failed")
            if attempt + 1 < MAX_ATTEMPTS:
                delay = _retry_after(response, attempt)
                if time.monotonic() + delay >= deadline - 2:
                    break
                await asyncio.sleep(delay)
    if last_error and last_error[1] == "HTTP 429":
        raise ProviderError(
            "provider_rate_limited", "OpenAI is rate limiting requests; retry shortly.", 429
        )
    raise ProviderError(
        last_error[0] if last_error else "provider_timeout",
        "The AI service is temporarily unavailable; retry your message.",
        503,
    )


def cached_tokens(usage: dict) -> int:
    details = usage.get("input_tokens_details") or {}
    return int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0


def parse_arguments(raw: str):
    try:
        value = json.loads(raw or "{}")
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None
