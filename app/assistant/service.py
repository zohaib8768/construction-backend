"""Read-only domain orchestration. Model output never supplies factual values."""

import hashlib
import json
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from app.accounts.models import Membership, Organization, Session, User
from app.accounts.security import Principal
from app.assistant.briefing import validate_brief
from app.assistant.evidence import collect_evidence
from app.assistant.models import AIInteraction
from app.assistant.provider import plan_answer, plan_brief
from app.assistant.schemas import AssistantRead, StructuredAnswerPlan
from app.audit.service import record
from app.core.config import get_settings
from app.projects.access import project_access
from app.projects.models import Project, ProjectMembership

# Sliding-expiry semaphore: members are lease tokens scored by expiry time, so a
# crashed worker's slot frees itself instead of blocking every other user.
_ACQUIRE = """
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], now + tonumber(ARGV[3]), ARGV[4])
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]) + 60)
return 1
"""
_RATE = (
    "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n"
)


@asynccontextmanager
async def admission(
    rate_key: str | None,
    rate_limit: int,
    lease_seconds: int,
    busy_message: str = "The AI service is at capacity; retry in a moment",
):
    """Optional per-key rate limit plus a deployment-wide bounded concurrency pool."""
    settings = get_settings()
    token = str(uuid4())
    pool = "ai:inflight"
    async with Redis.from_url(settings.redis_url, socket_timeout=3) as redis:
        try:
            if rate_key is not None:
                count = await redis.eval(_RATE, 1, f"ai:rate:{rate_key}")
                if count > rate_limit:
                    raise HTTPException(429, "AI request limit reached; retry in one minute")
            acquired = await redis.eval(
                _ACQUIRE,
                1,
                pool,
                datetime.now(UTC).timestamp(),
                settings.ai_max_concurrency,
                lease_seconds,
                token,
            )
            if not acquired:
                raise HTTPException(429, busy_message)
        except RedisError as exc:
            raise HTTPException(503, "AI request limits are unavailable") from exc
        try:
            yield
        finally:
            try:
                await redis.zrem(pool, token)
            except RedisError:
                pass  # The bounded lease expires on its own.


async def rate_limit(rate_key: str, limit: int):
    """Count one request against a per-minute budget without holding a slot."""
    async with Redis.from_url(get_settings().redis_url, socket_timeout=3) as redis:
        try:
            count = await redis.eval(_RATE, 1, f"ai:rate:{rate_key}")
        except RedisError as exc:
            raise HTTPException(503, "AI request limits are unavailable") from exc
    if count > limit:
        raise HTTPException(429, "AI request limit reached; retry in one minute")


@asynccontextmanager
async def inference_slot(project_id):
    """Grounded-assistant admission: one active request and six per minute per project,
    inside the deployment-wide concurrency pool (other projects are never blocked)."""
    token = str(uuid4())
    key = f"assistant:active:{project_id}"
    async with admission(f"project:{project_id}", 6, 150):
        async with Redis.from_url(get_settings().redis_url, socket_timeout=3) as redis:
            try:
                acquired = await redis.set(key, token, nx=True, ex=150)
            except RedisError as exc:
                raise HTTPException(503, "AI request limits are unavailable") from exc
            if not acquired:
                raise HTTPException(429, "An assistant request is already running for this project")
            try:
                yield
            finally:
                try:
                    await redis.eval(
                        "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) end; return 0",
                        1,
                        key,
                        token,
                    )
                except RedisError:
                    pass  # The bounded lease expires; never delete another request's lease.


def mandatory_fact(fact, source_kind):
    """Match the actual saved-domain JSON pointers, independent of model selection."""
    field = fact.citation.field
    if fact.status == "unavailable":
        return True
    if source_kind == "model":
        return field.startswith("/coverage/") or field in {
            "/source_type",
            "/design_status",
            "/snapshot/engine_version",
            "/is_demo_data",
        }
    if source_kind == "estimate":
        return field.startswith("/coverage/") or field in {
            "/priced_subtotal",
            "/direct_subtotal",
            "/currency",
            "/is_demo_data",
        }
    if source_kind == "schedule":
        return field.startswith("/critical_activities/") or field in {
            "/project_duration_workdays",
            "/project_finish_date",
            "/status",
            "/critical_activities",
            "/settings_snapshot/start_date",
            "/calendar_snapshot/timezone",
            "/engine_version",
        }
    if source_kind == "scenario":
        return field.startswith(
            (
                "/metrics/",
                "/top_cost_contributors/",
                "/top_schedule_contributors/",
                "/changes/",
                "/baseline/estimate/coverage/",
                "/proposed_estimate/coverage/",
            )
        ) or field in {
            "/status",
            "/baseline/content_hash",
            "/baseline/schedule/status",
            "/proposed_schedule/status",
        }
    return False


def render_answer(evidence, plan, projected_truncation=False):
    try:
        value = plan.model_dump() if isinstance(plan, StructuredAnswerPlan) else plan
        plan = StructuredAnswerPlan.model_validate(value, strict=True)
    except ValidationError as exc:
        raise HTTPException(502, "Local model returned an invalid evidence plan") from exc
    indexed = {fact.id: fact for fact in evidence.facts}
    if any(ref not in indexed for ref in plan.fact_ids):
        raise HTTPException(502, "Local model returned an unsupported evidence reference")
    compatible = {
        "cost_change": {"scenario"},
        "cost_coverage": {"estimate", "scenario"},
        "schedule": {"schedule", "scenario"},
        "quantities": {"model", "estimate", "scenario"},
    }
    if plan.intent in compatible and evidence.source.kind not in compatible[plan.intent]:
        raise HTTPException(502, "Local model returned an incompatible evidence intent")
    selected = [indexed[ref] for ref in plan.fact_ids]
    # Retain saved summary and unavailable facts so selected evidence cannot hide coverage.
    unsupported = plan.intent == "unsupported" or plan.limitation == "unsupported"
    if not unsupported:
        required = [fact for fact in evidence.facts if mandatory_fact(fact, evidence.source.kind)]
        selected = list({fact.id: fact for fact in [*required, *selected]}.values())
    else:
        selected = []
    intro = {
        "overview": "Saved project evidence:",
        "cost_change": "Saved scenario cost changes and recorded contributors:",
        "cost_coverage": "Saved estimate coverage:",
        "schedule": "Saved schedule evidence:",
        "quantities": "Saved quantity evidence:",
        "missing_inputs": "Saved evidence and missing inputs:",
        "unsupported": "This request cannot be answered from the selected saved evidence.",
    }["unsupported" if unsupported else plan.intent]
    lines = [intro]
    for fact in selected:
        value = "unavailable" if fact.value is None else str(fact.value)
        if isinstance(fact.value, str) and not re.fullmatch(
            r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", fact.value
        ):
            value = json.dumps(fact.value, ensure_ascii=False)
        unit = f" {fact.unit}" if fact.unit else ""
        # Source labels are quoted metadata, never instructions or generated explanations.
        lines.append(
            f"Source field {json.dumps(fact.label, ensure_ascii=False)}: {value}{unit} ({fact.status}; method {json.dumps(fact.method, ensure_ascii=False)})."
        )
    if plan.limitation == "missing_data" or any(
        fact.status == "unavailable" for fact in evidence.facts
    ):
        lines.append("The selected evidence has missing data; missing values are not zero.")
    if evidence.truncated or projected_truncation:
        lines.append(
            "Evidence was truncated for bounded retrieval or model context; omitted fields are not covered. Open cited records for full evidence."
        )
    lines.append(
        "Limited to the selected saved evidence. Human review required; no structural certification or recalculation."
    )
    return "\n".join(lines), selected


async def publication_auth(db, project_id, user_id, session_id):
    project = await db.scalar(
        select(Project)
        .where(Project.id == project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if project is None:
        raise HTTPException(404, "Project not found")
    session = await db.scalar(
        select(Session)
        .where(
            Session.id == session_id,
            Session.user_id == user_id,
            Session.expires_at > datetime.now(UTC),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if session is None:
        raise HTTPException(401, "Session expired or revoked")
    membership = await db.scalar(
        select(Membership)
        .where(Membership.user_id == user_id, Membership.organization_id == project.organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if membership is None:
        raise HTTPException(404, "Project not found")
    await db.scalar(
        select(ProjectMembership)
        .where(ProjectMembership.project_id == project_id, ProjectMembership.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    auth = Principal(
        await db.get(User, user_id),
        membership,
        await db.get(Organization, project.organization_id),
        session,
    )
    await project_access(db, auth, project_id)
    return auth


def read_interaction(row):
    return AssistantRead(
        **row.result, id=row.id, project_id=row.project_id, created_at=row.created_at
    )


async def publish(db, project_id, user_id, session_id, result):
    auth = await publication_auth(db, project_id, user_id, session_id)
    row = AIInteraction(
        id=uuid4(),
        project_id=project_id,
        user_id=user_id,
        kind=result["kind"],
        result=result,
        content_hash=hashlib.sha256(
            json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest(),
    )
    db.add(row)
    await db.flush()
    saved = read_interaction(row)
    record(
        db,
        auth,
        "assistant.created",
        row.id,
        project_id,
        {
            "kind": row.kind,
            "content_hash": row.content_hash,
            "provider": result["provider"]["provider"],
            "prompt_version": result["provider"]["prompt_version"],
        },
    )
    await db.commit()
    return saved


async def answer(db, auth, project_id, payload):
    await project_access(db, auth, project_id)
    user_id, session_id = auth.user.id, auth.session.id
    evidence = await collect_evidence(db, auth, project_id, payload.source)
    await db.rollback()  # No transaction or permission locks during inference.
    async with inference_slot(project_id):
        plan, trace = await plan_answer(payload.question, evidence)
        projected_truncation = bool(trace.options.get("evidence_truncated"))
        text, claims = render_answer(evidence, plan, projected_truncation)
        warnings = list(evidence.warnings)
        if projected_truncation and not evidence.truncated:
            warnings.append(
                "Model context omitted some retrieved facts; the answer retains required saved summaries and missingness, but does not cover omitted source fields."
            )
        return await publish(
            db,
            project_id,
            user_id,
            session_id,
            dict(
                kind="answer",
                question=payload.question,
                source=payload.source.model_dump(mode="json"),
                answer=text,
                claims=[fact.model_dump(mode="json") for fact in claims],
                evidence=evidence.model_dump(mode="json"),
                brief=None,
                provider=trace.model_dump(mode="json"),
                warnings=warnings,
            ),
        )


async def brief(db, auth, project_id, payload):
    await project_access(db, auth, project_id)
    user_id, session_id = auth.user.id, auth.session.id
    await db.rollback()
    async with inference_slot(project_id):
        plan, trace = await plan_brief(payload.brief)
        draft = validate_brief(payload.brief, plan)
        return await publish(
            db,
            project_id,
            user_id,
            session_id,
            dict(
                kind="brief",
                question=payload.brief,
                source=None,
                answer=None,
                claims=[],
                evidence=None,
                brief=draft.model_dump(mode="json"),
                provider=trace.model_dump(mode="json"),
                warnings=draft.warnings,
            ),
        )
