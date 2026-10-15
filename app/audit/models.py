from uuid import UUID

from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class AuditEvent(IdentityMixin, Base):
    __tablename__ = "audit_events"
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    # Keep project reference as an identifier so deleting a project preserves history.
    project_id: Mapped[UUID | None]
    action: Mapped[str] = mapped_column(String(100))
    object_id: Mapped[UUID]
    details: Mapped[dict] = mapped_column(JSON)
