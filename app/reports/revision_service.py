from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.audit.service import record
from app.models.revision_diff import REPORT_VERSION
from app.models.revision_service import content_hash, find_comparison, fresh_auth, read_comparison
from app.projects.access import project_access
from app.reports.revision_models import ComparisonReview
from app.reports.revision_schemas import ReviewRead

MAX_REVIEWS = 500


def review_hash(review):
    return content_hash(review.model_dump(mode="json", exclude={"content_hash"}))


def verify_review(review):
    if review.report_version != REPORT_VERSION:
        raise HTTPException(409, "Pinned IFC revision review report is unavailable")
    if review.content_hash != review_hash(review):
        raise HTTPException(409, "Saved IFC review provenance hash does not match")
    return review


def read_review(row):
    try:
        review = ReviewRead.model_validate(row)
    except ValidationError as exc:
        raise HTTPException(409, "Saved IFC review does not match its pinned contract") from exc
    return verify_review(review)


async def latest_review(db, project_id, comparison_id):
    return await db.scalar(
        select(ComparisonReview)
        .where(
            ComparisonReview.project_id == project_id,
            ComparisonReview.comparison_id == comparison_id,
        )
        .order_by(ComparisonReview.ordinal.desc())
        .limit(1)
    )


async def review_prefix(db, project_id, comparison_id, review_id):
    comparison = read_comparison(await find_comparison(db, project_id, comparison_id))
    cutoff = await db.scalar(
        select(ComparisonReview).where(
            ComparisonReview.id == review_id,
            ComparisonReview.project_id == project_id,
            ComparisonReview.comparison_id == comparison_id,
        )
    )
    if cutoff is None:
        raise HTTPException(404, "IFC comparison review not found")
    rows = (
        await db.scalars(
            select(ComparisonReview)
            .where(
                ComparisonReview.project_id == project_id,
                ComparisonReview.comparison_id == comparison_id,
                ComparisonReview.ordinal <= cutoff.ordinal,
            )
            .order_by(ComparisonReview.ordinal)
        )
    ).all()
    previous = None
    status = "needs_review"
    reviews = []
    for expected_ordinal, row in enumerate(rows, 1):
        review = read_review(row)
        if review.decision == "approve":
            status = "approved"
            if not review.confirm_review or comparison.result.approval_blockers:
                raise HTTPException(409, "Saved approval has unresolved comparison evidence")
        elif review.decision == "request_changes":
            status = "request_changes"
        if (
            review.ordinal != expected_ordinal
            or review.previous_review_id != (previous.id if previous else None)
            or review.previous_review_hash != (previous.content_hash if previous else None)
            or review.comparison_hash != comparison.content_hash
            or review.status_after != status
        ):
            raise HTTPException(409, "Saved IFC review chain does not match its provenance")
        reviews.append(review)
        previous = review
    if not reviews or reviews[-1].id != review_id:
        raise HTTPException(409, "Saved IFC review cutoff chain is incomplete")
    return reviews


async def create_review(db, auth, project_id, comparison_id, payload):
    await project_access(db, auth, project_id, "review")
    auth, role = await fresh_auth(db, auth, project_id, "review")
    comparison = read_comparison(await find_comparison(db, project_id, comparison_id))
    latest = await latest_review(db, project_id, comparison_id)
    if payload.expected_review_id != (latest.id if latest else None):
        raise HTTPException(
            409, "Review history changed; refresh the latest review before submitting"
        )
    previous = None
    if latest:
        previous = (await review_prefix(db, project_id, comparison_id, latest.id))[-1]
    if previous and previous.ordinal >= MAX_REVIEWS:
        raise HTTPException(429, "This IFC comparison has reached its supported 500-review limit")
    if payload.decision == "approve" and comparison.result.approval_blockers:
        raise HTTPException(409, "Unresolved ambiguous or unmatched evidence prevents approval")
    status = previous.status_after if previous else "needs_review"
    if payload.decision == "approve":
        status = "approved"
    elif payload.decision == "request_changes":
        status = "request_changes"
    row = ComparisonReview(
        id=uuid4(),
        created_at=datetime.now(UTC),
        project_id=project_id,
        comparison_id=comparison_id,
        ordinal=previous.ordinal + 1 if previous else 1,
        actor_id=auth.user.id,
        actor_email=auth.user.email,
        actor_role=role,
        decision=payload.decision,
        comment=payload.comment,
        confirm_review=payload.confirm_review,
        previous_review_id=previous.id if previous else None,
        comparison_hash=comparison.content_hash,
        previous_review_hash=previous.content_hash if previous else None,
        status_after=status,
        report_version=comparison.result.report_version,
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
        "ifc.comparison.reviewed",
        row.id,
        project_id,
        {
            "comparison_id": str(comparison_id),
            "ordinal": row.ordinal,
            "decision": row.decision,
            "status_after": status,
            "comparison_hash": row.comparison_hash,
            "content_hash": row.content_hash,
        },
    )
    await db.commit()
    return saved
