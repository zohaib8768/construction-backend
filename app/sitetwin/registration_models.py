from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class SiteRegistration(IdentityMixin, Base):
    __tablename__ = "site_registrations"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal BETWEEN 1 AND 200", name="ordinal"),
        CheckConstraint("actor_role IN ('admin','manager','editor')", name="actor_role"),
        CheckConstraint("char_length(btrim(name)) BETWEEN 1 AND 200", name="name"),
        CheckConstraint("content_hash ~ '^[a-f0-9]{64}$'", name="hash"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    observation_id: Mapped[UUID] = mapped_column(
        ForeignKey("site_observations.id", ondelete="CASCADE")
    )
    model_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(200))
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(320))
    actor_role: Mapped[str] = mapped_column(String(20))
    engine_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
    calibration: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    provenance: Mapped[dict] = mapped_column(JSON)


class SiteRegistrationReview(IdentityMixin, Base):
    __tablename__ = "site_registration_reviews"
    __table_args__ = (
        UniqueConstraint("registration_id", "ordinal"),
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
    registration_id: Mapped[UUID] = mapped_column(
        ForeignKey("site_registrations.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(320))
    actor_role: Mapped[str] = mapped_column(String(20))
    decision: Mapped[str] = mapped_column(String(20))
    comment: Mapped[str] = mapped_column(String(2000))
    confirm_review: Mapped[bool]
    previous_review_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("site_registration_reviews.id", ondelete="CASCADE")
    )
    registration_hash: Mapped[str] = mapped_column(String(64))
    previous_review_hash: Mapped[str | None] = mapped_column(String(64))
    status_after: Mapped[str] = mapped_column(String(20))
    engine_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
