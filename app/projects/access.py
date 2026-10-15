from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.security import Principal
from app.projects.models import Project, ProjectMembership
from app.projects.schemas import ProjectRead


async def project_access(
    db: AsyncSession, auth: Principal, project_id: UUID, action: str = "read"
) -> tuple[Project, str]:
    project = await db.scalar(
        select(Project).where(
            Project.id == project_id, Project.organization_id == auth.membership.organization_id
        )
    )
    if project is None:
        raise HTTPException(404, "Project not found")
    role = (
        "admin"
        if auth.membership.role == "admin"
        else await db.scalar(
            select(ProjectMembership.role).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.user_id == auth.user.id,
            )
        )
    )
    if role is None:
        raise HTTPException(404, "Project not found")
    allowed = {
        "read": {"admin", "manager", "editor", "viewer", "reviewer"},
        "write": {"admin", "manager", "editor"},
        "manage": {"admin", "manager"},
        "review": {"admin", "manager", "reviewer"},
    }
    if role not in allowed[action]:
        raise HTTPException(403, "Your project role does not permit this action")
    return project, role


def project_read(project: Project, role: str) -> ProjectRead:
    return ProjectRead.model_validate(
        {
            **{
                field: getattr(project, field)
                for field in ProjectRead.model_fields
                if field != "role"
            },
            "role": role,
        }
    )
