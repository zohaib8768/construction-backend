from decimal import Decimal
from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class Quantity(IdentityMixin, Base):
    __tablename__ = "quantities"
    __table_args__ = (
        UniqueConstraint("element_id", "kind"),
        CheckConstraint(
            "(status = 'available' AND value IS NOT NULL AND value >= 0) OR (status = 'unavailable' AND value IS NULL)",
            name="coverage",
        ),
        CheckConstraint("unit IN ('m', 'm2', 'm3', 'each')", name="unit"),
    )
    element_id: Mapped[UUID] = mapped_column(
        ForeignKey("elements.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(50))
    value: Mapped[Decimal | None] = mapped_column(Numeric(48, 24))
    unit: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20))
    source_type: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(200))
    inputs: Mapped[dict] = mapped_column(JSON)
    warnings: Mapped[list] = mapped_column(JSON)
