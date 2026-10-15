from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class ComparisonReview(IdentityMixin, Base):
    __tablename__ = "ifc_comparison_reviews"
    __table_args__ = (
        UniqueConstraint("comparison_id", "ordinal"),
        CheckConstraint("ordinal > 0 AND ordinal <= 500", name="ordinal"),
        CheckConstraint("decision IN ('comment','request_changes','approve')", name="decision"),
        CheckConstraint(
            "status_after IN ('needs_review','request_changes','approved')", name="status"
        ),
        CheckConstraint("actor_role IN ('admin','manager','reviewer')", name="actor_role"),
        CheckConstraint("decision <> 'approve' OR confirm_review", name="confirm_approval"),
        CheckConstraint("char_length(btrim(comment)) BETWEEN 1 AND 2000", name="comment"),
        CheckConstraint("content_hash ~ '^[a-f0-9]{64}$'", name="hash"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    comparison_id: Mapped[UUID] = mapped_column(
        ForeignKey("ifc_comparisons.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(320))
    actor_role: Mapped[str] = mapped_column(String(20))
    decision: Mapped[str] = mapped_column(String(20))
    comment: Mapped[str] = mapped_column(String(2000))
    confirm_review: Mapped[bool]
    previous_review_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ifc_comparison_reviews.id", ondelete="CASCADE")
    )
    comparison_hash: Mapped[str] = mapped_column(String(64))
    previous_review_hash: Mapped[str | None] = mapped_column(String(64))
    status_after: Mapped[str] = mapped_column(String(20))
    report_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
