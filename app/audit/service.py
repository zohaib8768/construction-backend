from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.security import Principal
from app.audit.models import AuditEvent


def record(
    db: AsyncSession,
    auth: Principal,
    action: str,
    object_id: UUID,
    project_id: UUID | None = None,
    details: dict | None = None,
) -> None:
    db.add(
        AuditEvent(
            actor_id=auth.user.id,
            organization_id=auth.organization.id,
            project_id=project_id,
            action=action,
            object_id=object_id,
            details=details or {},
        )
    )
