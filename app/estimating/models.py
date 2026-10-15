from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class RateLibrary(IdentityMixin, Base):
    __tablename__ = "rate_libraries"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3))
    currency_rules_version: Mapped[str] = mapped_column(String(80))
    minor_units: Mapped[int]
    region: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(500))
    effective_date: Mapped[date]
    is_demo_data: Mapped[bool]
    source_hash: Mapped[str] = mapped_column(String(64))
    original_csv: Mapped[str] = mapped_column(Text)
    created_txid: Mapped[int] = mapped_column(BigInteger, server_default=text("txid_current()"))


class RateItem(IdentityMixin, Base):
    __tablename__ = "rate_items"
    __table_args__ = (
        UniqueConstraint("library_id", "cost_code"),
        CheckConstraint("unit_rate >= 0", name="rate"),
    )
    library_id: Mapped[UUID] = mapped_column(
        ForeignKey("rate_libraries.id", ondelete="CASCADE"), index=True
    )
    cost_code: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(20))
    unit: Mapped[str] = mapped_column(String(10))
    unit_rate: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    effective_date: Mapped[date]
    is_demo_data: Mapped[bool]
    source_row: Mapped[int]
    original_row: Mapped[dict] = mapped_column(JSON)


class EstimateVersion(IdentityMixin, Base):
    __tablename__ = "estimate_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal"),
        CheckConstraint("ordinal > 0", name="ordinal"),
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("design_snapshots.id", ondelete="CASCADE"))
    rate_library_id: Mapped[UUID] = mapped_column(
        ForeignKey("rate_libraries.id", ondelete="CASCADE")
    )
    ordinal: Mapped[int]
    name: Mapped[str] = mapped_column(String(200))
    calculation_rules_version: Mapped[str] = mapped_column(String(80))
    content_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
    created_txid: Mapped[int] = mapped_column(BigInteger, server_default=text("txid_current()"))


class EstimateLine(IdentityMixin, Base):
    __tablename__ = "estimate_lines"
    __table_args__ = (UniqueConstraint("estimate_id", "quantity_id"),)
    estimate_id: Mapped[UUID] = mapped_column(
        ForeignKey("estimate_versions.id", ondelete="CASCADE"), index=True
    )
    quantity_id: Mapped[UUID] = mapped_column(ForeignKey("quantities.id", ondelete="CASCADE"))
    element_id: Mapped[UUID] = mapped_column(ForeignKey("elements.id", ondelete="CASCADE"))
    rate_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("rate_items.id", ondelete="CASCADE")
    )
    amount: Mapped[Decimal | None] = mapped_column(Numeric(60, 6))
    result: Mapped[dict] = mapped_column(JSON)
