import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.accounts.models import Membership, Organization, Session, User
from app.accounts.security import Principal
from app.audit.service import record
from app.models.ifc_service import find_ifc, read_ifc
from app.models.revision_diff import ENGINE_VERSION, compare_revisions
from app.models.revision_models import IfcComparison
from app.models.revision_schemas import ComparisonRead, ComparisonSummary
from app.projects.access import project_access
from app.projects.models import Project, ProjectMembership

MAX_COMPARISON_BYTES = 16 * 1024 * 1024


def canonical_json(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def content_hash(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


async def locked_project(db, project_id):
    row = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Project not found")
    return row


async def fresh_auth(db, auth, project_id, action):
    """Refresh publication permissions while the project and authorization rows lock."""
    user_id, session_id = auth.user.id, auth.session.id
    project = await locked_project(db, project_id)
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
    if session is None or session.expires_at <= datetime.now(UTC):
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
    user = await db.scalar(
        select(User).where(User.id == user_id).execution_options(populate_existing=True)
    )
    fresh = Principal(
        user, membership, await db.get(Organization, project.organization_id), session
    )
    _, role = await project_access(db, fresh, project_id, action)
    return fresh, role


async def find_comparison(db, project_id, comparison_id):
    row = await db.scalar(
        select(IfcComparison).where(
            IfcComparison.id == comparison_id, IfcComparison.project_id == project_id
        )
    )
    if row is None:
        raise HTTPException(404, "IFC comparison not found")
    return row


def read_summary(row, latest_review=None):
    data = {
        field: getattr(row, field)
        for field in ComparisonSummary.model_fields
        if field not in {"review_status", "latest_review_id"}
    }
    return ComparisonSummary(
        **data,
        review_status=latest_review.status_after if latest_review else "needs_review",
        latest_review_id=latest_review.id if latest_review else None,
    )


def verify_comparison(comparison):
    if (
        comparison.engine_version != ENGINE_VERSION
        or comparison.result.engine_version != comparison.engine_version
    ):
        raise HTTPException(409, "Pinned IFC revision engine is unavailable")
    if comparison.content_hash != content_hash(comparison.result.model_dump(mode="json")):
        raise HTTPException(409, "Saved IFC comparison provenance hash does not match")
    return comparison


def read_comparison(row, latest_review=None):
    # Verify retained JSON, without replaying the newest matching/calculation rules.
    if row.content_hash != content_hash(row.result):
        raise HTTPException(409, "Saved IFC comparison provenance hash does not match")
    try:
        comparison = ComparisonRead(
            **read_summary(row, latest_review).model_dump(), result=row.result
        )
    except ValidationError as exc:
        raise HTTPException(
            409, "Saved IFC comparison evidence does not match its pinned contract"
        ) from exc
    if (
        comparison.result.before.id != row.before_model_version_id
        or comparison.result.after.id != row.after_model_version_id
        or comparison.result.before.project_id != row.project_id
        or comparison.result.after.project_id != row.project_id
    ):
        raise HTTPException(409, "Saved IFC comparison source references do not match")
    return verify_comparison(comparison)


async def create_comparison(db, auth, project_id, payload):
    await project_access(db, auth, project_id, "write")
    auth, role = await fresh_auth(db, auth, project_id, "write")
    before = await read_ifc(db, await find_ifc(db, project_id, payload.before_model_version_id))
    after = await read_ifc(db, await find_ifc(db, project_id, payload.after_model_version_id))
    try:
        result = compare_revisions(before, after)
    except ValueError as exc:
        raise HTTPException(
            422, "Saved IFC source evidence cannot be compared within supported scope"
        ) from exc
    frozen = result.model_dump(mode="json")
    if len(canonical_json(frozen).encode()) > MAX_COMPARISON_BYTES:
        raise HTTPException(422, "Frozen IFC comparison exceeds the supported 16 MiB limit")
    ordinal = (
        await db.scalar(
            select(func.max(IfcComparison.ordinal)).where(IfcComparison.project_id == project_id)
        )
        or 0
    ) + 1
    row = IfcComparison(
        id=uuid4(),
        project_id=project_id,
        ordinal=ordinal,
        name=payload.name,
        before_model_version_id=before.id,
        after_model_version_id=after.id,
        actor_id=auth.user.id,
        actor_email=auth.user.email,
        actor_role=role,
        engine_version=result.engine_version,
        content_hash=content_hash(frozen),
        result=frozen,
    )
    if auth.session.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "Session expired or revoked")
    db.add(row)
    await db.flush()
    saved = read_comparison(row)
    record(
        db,
        auth,
        "ifc.comparison.created",
        row.id,
        project_id,
        {
            "ordinal": ordinal,
            "before_model_version_id": str(before.id),
            "after_model_version_id": str(after.id),
            "content_hash": row.content_hash,
            "engine_version": row.engine_version,
            "counts": result.counts.model_dump(),
        },
    )
    await db.commit()
    return saved
