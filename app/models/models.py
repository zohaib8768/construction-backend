from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class Asset(IdentityMixin, Base):
    __tablename__ = "assets"
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    object_key: Mapped[str] = mapped_column(String(36), unique=True)
    filename: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int]
    scan_status: Mapped[str] = mapped_column(String(30))


class ModelVersion(IdentityMixin, Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal", name="uq_model_versions_project_ordinal"),
        UniqueConstraint("project_id", "id", name="uq_model_versions_project_identity"),
        ForeignKeyConstraint(
            ["project_id", "parent_version_id"],
            ["model_versions.project_id", "model_versions.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("ordinal > 0", name="ordinal"),
        CheckConstraint(
            "(source_type = 'concept' AND design_status = 'conceptual' AND asset_id IS NULL) OR (source_type = 'ifc' AND design_status = 'model_assisted' AND asset_id IS NOT NULL)",
            name="concept",
        ),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    ordinal: Mapped[int]
    parent_version_id: Mapped[UUID | None]
    source_type: Mapped[str] = mapped_column(String(20))
    design_status: Mapped[str] = mapped_column(String(20))
    asset_id: Mapped[UUID | None] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"))
    created_txid: Mapped[int] = mapped_column(BigInteger, server_default=text("txid_current()"))
