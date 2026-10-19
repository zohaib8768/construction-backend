"""Recheck current write access after bounded external/native work, under publication locks."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select

from app.accounts.models import Membership, Organization, Session, User
from app.accounts.security import Principal
from app.projects.access import project_access
from app.projects.models import Project, ProjectMembership


async def publication_auth(db, auth, project_id, action):
    user_id, session_id = auth.user.id, auth.session.id
    project = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
    if project is None:
        raise HTTPException(404, "Project not found")
    session = await db.scalar(
        select(Session)
        .where(Session.id == session_id, Session.user_id == user_id)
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
