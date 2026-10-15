from uuid import UUID

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class DesignSnapshot(IdentityMixin, Base):
    __tablename__ = "design_snapshots"
    model_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), unique=True
    )
    original_input: Mapped[dict] = mapped_column(JSON)
    parameters: Mapped[dict] = mapped_column(JSON)
    coordinate_system: Mapped[str] = mapped_column(String(50))
    canonical_unit_system: Mapped[str] = mapped_column(String(10))
    engine_version: Mapped[str] = mapped_column(String(50))
    content_hash: Mapped[str] = mapped_column(String(64))
    assumptions: Mapped[list] = mapped_column(JSON)
    exclusions: Mapped[list] = mapped_column(JSON)


class Element(IdentityMixin, Base):
    __tablename__ = "elements"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "key"),
        UniqueConstraint(
            "snapshot_id", "external_guid", name="uq_elements_snapshot_id_external_guid"
        ),
    )
    snapshot_id: Mapped[UUID] = mapped_column(
        ForeignKey("design_snapshots.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(50))
    external_guid: Mapped[str | None] = mapped_column(String(22))
    element_type: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(100))
    storey: Mapped[int | None]
    geometry: Mapped[dict] = mapped_column(JSON)
    source_type: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(200))
    inputs: Mapped[dict] = mapped_column(JSON)
