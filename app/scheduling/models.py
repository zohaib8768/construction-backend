from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class ActivityVersion(IdentityMixin, Base):
    __tablename__ = "activity_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(500))
    is_demo_data: Mapped[bool]
    activities_hash: Mapped[str] = mapped_column(String(64))
    dependencies_hash: Mapped[str] = mapped_column(String(64))
    original_activities: Mapped[str] = mapped_column(Text)
    original_dependencies: Mapped[str] = mapped_column(Text)
    created_txid: Mapped[int] = mapped_column(BigInteger, server_default=text("txid_current()"))


class Activity(IdentityMixin, Base):
    __tablename__ = "activities"
    __table_args__ = (
        UniqueConstraint("version_id", "key"),
        CheckConstraint("duration_workdays >= 0 AND duration_workdays <= 10000", name="duration"),
    )
    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("activity_versions.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(200))
    duration_workdays: Mapped[int | None]
    source_row: Mapped[int]
    original_row: Mapped[dict] = mapped_column(JSON)


class Dependency(IdentityMixin, Base):
    __tablename__ = "dependencies"
    __table_args__ = (
        UniqueConstraint("version_id", "predecessor_id", "successor_id"),
        CheckConstraint("predecessor_id <> successor_id", name="different_nodes"),
    )
    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("activity_versions.id", ondelete="CASCADE"), index=True
    )
    predecessor_id: Mapped[UUID] = mapped_column(ForeignKey("activities.id", ondelete="CASCADE"))
    successor_id: Mapped[UUID] = mapped_column(ForeignKey("activities.id", ondelete="CASCADE"))
    source_row: Mapped[int]
    original_row: Mapped[dict] = mapped_column(JSON)


class CalendarVersion(IdentityMixin, Base):
    __tablename__ = "calendar_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    settings: Mapped[dict] = mapped_column(JSON)
    content_hash: Mapped[str] = mapped_column(String(64))
    created_txid: Mapped[int] = mapped_column(BigInteger, server_default=text("txid_current()"))


class ScheduleRun(IdentityMixin, Base):
    __tablename__ = "schedule_runs"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    activity_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("activity_versions.id", ondelete="CASCADE")
    )
    calendar_id: Mapped[UUID] = mapped_column(
        ForeignKey("calendar_versions.id", ondelete="CASCADE")
    )
    snapshot_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("design_snapshots.id", ondelete="CASCADE")
    )
    engine_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
    created_txid: Mapped[int] = mapped_column(BigInteger, server_default=text("txid_current()"))


class ScheduleLine(IdentityMixin, Base):
    __tablename__ = "schedule_lines"
    __table_args__ = (UniqueConstraint("run_id", "activity_id"),)
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("schedule_runs.id", ondelete="CASCADE"), index=True
    )
    activity_id: Mapped[UUID] = mapped_column(ForeignKey("activities.id", ondelete="CASCADE"))
    quantity_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("quantities.id", ondelete="CASCADE")
    )
    result: Mapped[dict] = mapped_column(JSON)
