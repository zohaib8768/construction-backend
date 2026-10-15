from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class Baseline(IdentityMixin, Base):
    __tablename__ = "baselines"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    model_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE")
    )
    estimate_id: Mapped[UUID] = mapped_column(
        ForeignKey("estimate_versions.id", ondelete="CASCADE")
    )
    schedule_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("schedule_runs.id", ondelete="CASCADE")
    )
    engine_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


class ScenarioRun(IdentityMixin, Base):
    __tablename__ = "scenario_runs"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    baseline_id: Mapped[UUID] = mapped_column(ForeignKey("baselines.id", ondelete="CASCADE"))
    engine_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
