from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class IfcComparison(IdentityMixin, Base):
    __tablename__ = "ifc_comparisons"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
        CheckConstraint(
            "before_model_version_id <> after_model_version_id", name="distinct_sources"
        ),
        CheckConstraint("actor_role IN ('admin','manager','editor')", name="actor_role"),
        CheckConstraint("char_length(btrim(name)) BETWEEN 1 AND 200", name="name"),
        CheckConstraint("content_hash ~ '^[a-f0-9]{64}$'", name="hash"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    before_model_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE")
    )
    after_model_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE")
    )
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(320))
    actor_role: Mapped[str] = mapped_column(String(20))
    engine_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
