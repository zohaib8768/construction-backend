from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.accounts.models import Membership, User
from app.accounts.security import Auth, require_admin
from app.audit.service import record
from app.core.db import DB
from app.projects.access import project_access, project_read
from app.projects.models import Project, ProjectMembership
from app.projects.schemas import (
    AssignMember,
    ProjectInput,
    ProjectList,
    ProjectMemberRead,
    ProjectRead,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("/", response_model=ProjectList)
async def list_projects(
    auth: Auth, db: DB, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)
):
    query = select(Project).where(Project.organization_id == auth.organization.id)
    if auth.membership.role != "admin":
        query = query.join(ProjectMembership).where(ProjectMembership.user_id == auth.user.id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    projects = (
        await db.scalars(
            query.order_by(Project.created_at.desc(), Project.id).offset(offset).limit(limit)
        )
    ).all()
    roles = dict(
        (
            await db.execute(
                select(ProjectMembership.project_id, ProjectMembership.role).where(
                    ProjectMembership.user_id == auth.user.id
                )
            )
        ).all()
    )
    return ProjectList(
        items=[
            project_read(p, "admin" if auth.membership.role == "admin" else roles[p.id])
            for p in projects
        ],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.post("/", response_model=ProjectRead, status_code=201)
async def create_project(payload: ProjectInput, auth: Auth, db: DB):
    require_admin(auth)
    project = Project(organization_id=auth.organization.id, **payload.model_dump())
    db.add(project)
    await db.flush()
    db.add(ProjectMembership(project_id=project.id, user_id=auth.user.id, role="manager"))
    record(db, auth, "project.created", project.id, project.id, {"after": payload.model_dump()})
    await db.commit()
    return project_read(project, "admin")


@router.get("/{project_id}/", response_model=ProjectRead)
async def get_project(project_id: UUID, auth: Auth, db: DB):
    project, role = await project_access(db, auth, project_id)
    return project_read(project, role)


@router.put("/{project_id}/", response_model=ProjectRead)
async def update_project(project_id: UUID, payload: ProjectInput, auth: Auth, db: DB):
    project, role = await project_access(db, auth, project_id, "write")
    before = project_read(project, role).model_dump(mode="json")
    for field, value in payload.model_dump().items():
        setattr(project, field, value)
    record(
        db,
        auth,
        "project.updated",
        project.id,
        project.id,
        {"before": before, "after": payload.model_dump()},
    )
    await db.commit()
    return project_read(project, role)


@router.delete("/{project_id}/", status_code=204)
async def delete_project(project_id: UUID, auth: Auth, db: DB):
    project, role = await project_access(db, auth, project_id, "manage")
    record(
        db,
        auth,
        "project.deleted",
        project.id,
        project.id,
        {"before": project_read(project, role).model_dump(mode="json")},
    )
    # Asset rows cascade; files are retained privately until an explicit retention policy.
    await db.delete(project)
    await db.commit()


@router.get("/{project_id}/members/", response_model=list[ProjectMemberRead])
async def list_members(project_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "manage")
    rows = (
        await db.execute(
            select(ProjectMembership, User.email)
            .join(User)
            .where(ProjectMembership.project_id == project_id)
            .order_by(User.email)
        )
    ).all()
    return [ProjectMemberRead(user_id=m.user_id, role=m.role, email=email) for m, email in rows]


@router.put("/{project_id}/members/", response_model=ProjectMemberRead)
async def assign_member(project_id: UUID, payload: AssignMember, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "manage")
    user = await db.scalar(
        select(User)
        .join(Membership)
        .where(User.id == payload.user_id, Membership.organization_id == auth.organization.id)
    )
    if not user:
        raise HTTPException(404, "Organization member not found")
    member = await db.get(ProjectMembership, (project_id, user.id))
    if member:
        member.role = payload.role
    else:
        db.add(ProjectMembership(project_id=project_id, user_id=user.id, role=payload.role))
    record(db, auth, "project.member_assigned", user.id, project_id, {"role": payload.role})
    await db.commit()
    return ProjectMemberRead(user_id=user.id, email=user.email, role=payload.role)


@router.delete("/{project_id}/members/{user_id}/", status_code=204)
async def remove_member(project_id: UUID, user_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "manage")
    member = await db.get(ProjectMembership, (project_id, user_id))
    if not member:
        raise HTTPException(404, "Project member not found")
    await db.delete(member)
    record(db, auth, "project.member_removed", user_id, project_id)
    await db.commit()
