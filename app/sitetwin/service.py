import asyncio
import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.audit.service import record
from app.models.storage import asset_path
from app.projects.access import project_access
from app.sitetwin.models import SiteObservation, SiteReview
from app.sitetwin.schemas import ENGINE_VERSION, ObservationRead
from app.sitetwin.schemas import SiteReviewRead as ReviewRead
from app.sitetwin.security import publication_auth
from app.sitetwin.storage import decode_isolated, photo_evidence, publish_file, stage_source

MAX_OBSERVATIONS = 200
MAX_REVIEWS = 500
# The supported Compose API runs one process. Fail fast rather than queuing
# untrusted uploads or starting concurrent memory-bounded native children.
photo_admission = asyncio.Lock()


async def settle_commit(db):
    """Learn the commit outcome before deciding whether private files can go.

    Client cancellation must neither cancel the database commit nor race file
    cleanup against a transaction that may already have been committed.
    """
    task = asyncio.create_task(db.commit())
    cancelled = False
    while True:
        try:
            await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            cancelled = True
            if task.done():
                task.result()
                break
    return cancelled


def content_hash(value):
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def observation_hash(value):
    return content_hash(
        value.model_dump(mode="json", exclude={"content_hash", "review_status", "latest_review_id"})
    )


def review_hash(value):
    return content_hash(value.model_dump(mode="json", exclude={"content_hash"}))


def read_observation(row, latest=None):
    try:
        result = ObservationRead(
            **{
                key: getattr(row, key)
                for key in ObservationRead.model_fields
                if key not in {"review_status", "latest_review_id"}
            },
            review_status=latest.status_after if latest else "needs_review",
            latest_review_id=latest.id if latest else None,
        )
    except ValidationError as exc:
        raise HTTPException(
            409, "Saved site observation does not match its pinned contract"
        ) from exc
    if result.engine_version != ENGINE_VERSION or result.content_hash != observation_hash(result):
        raise HTTPException(409, "Saved site observation provenance does not match")
    return result


def read_review(row):
    try:
        result = ReviewRead.model_validate(row)
    except ValidationError as exc:
        raise HTTPException(409, "Saved site review does not match its pinned contract") from exc
    if result.engine_version != ENGINE_VERSION or result.content_hash != review_hash(result):
        raise HTTPException(409, "Saved site review provenance does not match")
    return result


async def find_observation(db, project_id, observation_id):
    row = await db.scalar(
        select(SiteObservation).where(
            SiteObservation.id == observation_id, SiteObservation.project_id == project_id
        )
    )
    if row is None:
        raise HTTPException(404, "Site observation not found")
    return row


async def latest_review(db, project_id, observation_id):
    return await db.scalar(
        select(SiteReview)
        .where(SiteReview.project_id == project_id, SiteReview.observation_id == observation_id)
        .order_by(SiteReview.ordinal.desc())
        .limit(1)
    )


async def review_chain(db, project_id, observation_id, review_id=None):
    observation = read_observation(await find_observation(db, project_id, observation_id))
    cutoff = None
    if review_id:
        cutoff = await db.scalar(
            select(SiteReview).where(
                SiteReview.id == review_id,
                SiteReview.project_id == project_id,
                SiteReview.observation_id == observation_id,
            )
        )
        if cutoff is None:
            raise HTTPException(404, "Site observation review not found")
    query = select(SiteReview).where(
        SiteReview.project_id == project_id, SiteReview.observation_id == observation_id
    )
    if cutoff:
        query = query.where(SiteReview.ordinal <= cutoff.ordinal)
    rows = (await db.scalars(query.order_by(SiteReview.ordinal).limit(MAX_REVIEWS + 1))).all()
    if len(rows) > MAX_REVIEWS:
        raise HTTPException(409, "Saved site review chain exceeds its supported bound")
    result, previous, status = [], None, "needs_review"
    for ordinal, row in enumerate(rows, 1):
        review = read_review(row)
        if review.decision == "verify":
            if not review.confirm_review:
                raise HTTPException(409, "Saved verification lacks explicit confirmation")
            status = "verified"
        elif review.decision == "reject":
            status = "rejected"
        if (
            review.ordinal != ordinal
            or review.previous_review_id != (previous.id if previous else None)
            or review.previous_review_hash != (previous.content_hash if previous else None)
            or review.observation_hash != observation.content_hash
            or review.status_after != status
        ):
            raise HTTPException(409, "Saved site review chain does not match its provenance")
        result.append(review)
        previous = review
    if cutoff and (not result or result[-1].id != cutoff.id):
        raise HTTPException(409, "Saved site review cutoff is incomplete")
    return result


async def check_capacity(db, project_id):
    count = await db.scalar(
        select(func.count())
        .select_from(SiteObservation)
        .where(SiteObservation.project_id == project_id)
    )
    if count >= MAX_OBSERVATIONS:
        raise HTTPException(429, "This project has reached its supported 200-observation limit")


async def create_observation(db, auth, project_id, payload, upload):
    published = []
    committed = False
    try:
        await project_access(db, auth, project_id, "write")
        await check_capacity(db, project_id)
        if photo_admission.locked():
            raise HTTPException(
                429, "Another photograph is being validated; try again after it completes"
            )
        async with photo_admission:
            with tempfile.TemporaryDirectory(prefix="sitetwin-photo-") as temporary:
                source, preview = Path(temporary) / "source", Path(temporary) / "preview.png"
                source_size, source_hash = await stage_source(upload, source)
                decoded = await decode_isolated(source, source_hash, preview)
                photo = photo_evidence(upload, source_size, source_hash, decoded, preview)
                auth, role = await publication_auth(db, auth, project_id, "write")
                await check_capacity(db, project_id)
                ordinal = (
                    await db.scalar(
                        select(func.max(SiteObservation.ordinal)).where(
                            SiteObservation.project_id == project_id
                        )
                    )
                    or 0
                ) + 1
                source_key = publish_file(source, photo.source_hash, photo.source_size_bytes)
                published.append(source_key)
                preview_key = publish_file(preview, photo.preview_hash, photo.preview_size_bytes)
                published.append(preview_key)
                row = SiteObservation(
                    id=uuid4(),
                    created_at=datetime.now(UTC),
                    project_id=project_id,
                    ordinal=ordinal,
                    **payload.model_dump(),
                    actor_id=auth.user.id,
                    actor_email=auth.user.email,
                    actor_role=role,
                    source_key=source_key,
                    preview_key=preview_key,
                    photo=photo.model_dump(mode="json"),
                    engine_version=ENGINE_VERSION,
                    content_hash="",
                )
                raw = {
                    key: getattr(row, key)
                    for key in ObservationRead.model_fields
                    if key not in {"review_status", "latest_review_id"}
                }
                row.content_hash = observation_hash(ObservationRead(**raw))
                if auth.session.expires_at <= datetime.now(UTC):
                    raise HTTPException(401, "Session expired or revoked")
                db.add(row)
                await db.flush()
                saved = read_observation(row)
                record(
                    db,
                    auth,
                    "sitetwin.observation.created",
                    row.id,
                    project_id,
                    {
                        "ordinal": ordinal,
                        "content_hash": row.content_hash,
                        "source_hash": photo.source_hash,
                        "preview_hash": photo.preview_hash,
                        "engine_version": ENGINE_VERSION,
                        "is_demo_data": payload.is_demo_data,
                    },
                )
                cancelled = await settle_commit(db)
                committed = True
                if cancelled:
                    raise asyncio.CancelledError
                return saved
    finally:
        try:
            await upload.close()
        finally:
            if not committed:
                for key in published:
                    asset_path(str(key)).unlink(missing_ok=True)


async def create_review(db, auth, project_id, observation_id, payload):
    await project_access(db, auth, project_id, "review")
    auth, role = await publication_auth(db, auth, project_id, "review")
    observation = read_observation(await find_observation(db, project_id, observation_id))
    chain = await review_chain(db, project_id, observation_id)
    previous = chain[-1] if chain else None
    if payload.expected_review_id != (previous.id if previous else None):
        raise HTTPException(
            409, "Review history changed; refresh the latest review before submitting"
        )
    if len(chain) >= MAX_REVIEWS:
        raise HTTPException(429, "This observation has reached its supported 500-review limit")
    status = previous.status_after if previous else "needs_review"
    if payload.decision == "verify":
        status = "verified"
    elif payload.decision == "reject":
        status = "rejected"
    row = SiteReview(
        id=uuid4(),
        created_at=datetime.now(UTC),
        project_id=project_id,
        observation_id=observation_id,
        ordinal=len(chain) + 1,
        actor_id=auth.user.id,
        actor_email=auth.user.email,
        actor_role=role,
        decision=payload.decision,
        comment=payload.comment,
        confirm_review=payload.confirm_review,
        previous_review_id=previous.id if previous else None,
        observation_hash=observation.content_hash,
        previous_review_hash=previous.content_hash if previous else None,
        status_after=status,
        engine_version=ENGINE_VERSION,
        content_hash="",
    )
    row.content_hash = review_hash(ReviewRead.model_validate(row))
    if auth.session.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "Session expired or revoked")
    db.add(row)
    await db.flush()
    saved = read_review(row)
    record(
        db,
        auth,
        "sitetwin.observation.reviewed",
        row.id,
        project_id,
        {
            "observation_id": str(observation_id),
            "ordinal": row.ordinal,
            "decision": row.decision,
            "status_after": status,
            "content_hash": row.content_hash,
            "observation_hash": row.observation_hash,
        },
    )
    await db.commit()
    return saved
