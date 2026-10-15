from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class SiteObservation(IdentityMixin, Base):
    __tablename__ = "site_observations"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal BETWEEN 1 AND 200", name="ordinal"),
        CheckConstraint("actor_role IN ('admin','manager','editor')", name="actor_role"),
        CheckConstraint("char_length(btrim(location)) BETWEEN 1 AND 200", name="location"),
        CheckConstraint("char_length(btrim(description)) BETWEEN 1 AND 2000", name="description"),
        CheckConstraint("content_hash ~ '^[a-f0-9]{64}$'", name="hash"),
        CheckConstraint("source_key <> preview_key", name="distinct_files"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    location: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(2000))
    is_demo_data: Mapped[bool]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(320))
    actor_role: Mapped[str] = mapped_column(String(20))
    source_key: Mapped[UUID] = mapped_column(unique=True)
    preview_key: Mapped[UUID] = mapped_column(unique=True)
    photo: Mapped[dict] = mapped_column(JSON)
    content_hash: Mapped[str] = mapped_column(String(64))
    engine_version: Mapped[str] = mapped_column(String(80))


class SiteReview(IdentityMixin, Base):
    __tablename__ = "site_observation_reviews"
    __table_args__ = (
        UniqueConstraint("observation_id", "ordinal"),
        CheckConstraint("ordinal BETWEEN 1 AND 500", name="ordinal"),
        CheckConstraint("actor_role IN ('admin','manager','reviewer')", name="actor_role"),
        CheckConstraint("decision IN ('comment','verify','reject')", name="decision"),
        CheckConstraint("status_after IN ('needs_review','verified','rejected')", name="status"),
        CheckConstraint("decision <> 'verify' OR confirm_review", name="confirm_verification"),
        CheckConstraint("char_length(btrim(comment)) BETWEEN 1 AND 2000", name="comment"),
        CheckConstraint("content_hash ~ '^[a-f0-9]{64}$'", name="hash"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    observation_id: Mapped[UUID] = mapped_column(
        ForeignKey("site_observations.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(320))
    actor_role: Mapped[str] = mapped_column(String(20))
    decision: Mapped[str] = mapped_column(String(20))
    comment: Mapped[str] = mapped_column(String(2000))
    confirm_review: Mapped[bool]
    previous_review_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("site_observation_reviews.id", ondelete="CASCADE")
    )
    observation_hash: Mapped[str] = mapped_column(String(64))
    previous_review_hash: Mapped[str | None] = mapped_column(String(64))
    status_after: Mapped[str] = mapped_column(String(20))
    engine_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
