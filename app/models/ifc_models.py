from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class IfcImportJob(IdentityMixin, Base):
    __tablename__ = "ifc_import_jobs"
    __table_args__ = (
        UniqueConstraint("project_id", "idempotency_key"),
        ForeignKeyConstraint(
            ["project_id", "parent_version_id"],
            ["model_versions.project_id", "model_versions.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(parent_version_id IS NULL) = (edit_provenance IS NULL)", name="edit_pair"
        ),
        CheckConstraint("status IN ('queued','running','completed','failed')", name="status"),
        CheckConstraint("attempt BETWEEN 1 AND 3", name="attempt"),
        CheckConstraint(
            "(status = 'completed' AND model_version_id IS NOT NULL) OR (status <> 'completed' AND model_version_id IS NULL)",
            name="publication",
        ),
        CheckConstraint(
            "((status = 'running' AND claim_token IS NOT NULL AND started_at IS NOT NULL AND finished_at IS NULL) OR (status <> 'running' AND claim_token IS NULL)) AND (status <> 'completed' OR (viewer_key IS NOT NULL AND viewer_hash IS NOT NULL AND finished_at IS NOT NULL))",
            name="lifecycle",
        ),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    asset_id: Mapped[UUID] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"))
    idempotency_key: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(500))
    is_demo_data: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempt: Mapped[int] = mapped_column(default=1)
    engine_version: Mapped[str] = mapped_column(String(50), default="ifc-import/1.0.0")
    claim_token: Mapped[UUID | None]
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(String(500))
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    model_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), unique=True
    )
    viewer_key: Mapped[str | None] = mapped_column(String(36))
    viewer_hash: Mapped[str | None] = mapped_column(String(64))

    parent_version_id: Mapped[UUID | None]
    edit_provenance: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
