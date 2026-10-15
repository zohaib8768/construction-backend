import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.currencies import MINOR_UNITS, validate_currency

Unit = Literal["m", "m2", "m3", "kg", "h", "each"]
Category = Literal["material", "labor", "equipment", "subcontract", "other"]


def iso_date(value):
    if not isinstance(value, date) and (
        not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
    ):
        raise ValueError("Use an explicit ISO date YYYY-MM-DD")
    return value


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def no_controls(cls, value):
        if isinstance(value, str) and any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Use single-line text without control characters")
        return value


class LibraryInput(StrictInput):
    name: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=500)
    region: str = Field(min_length=1, max_length=100)
    currency: str = Field(pattern=r"^[A-Z]{3}$", json_schema_extra={"enum": sorted(MINOR_UNITS)})
    effective_date: date
    _currency = field_validator("currency")(validate_currency)

    _date = field_validator("effective_date", mode="before")(iso_date)


class RateInput(StrictInput):
    cost_code: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
    description: str = Field(min_length=1, max_length=500)
    category: Category
    unit: Unit
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    rate: str
    effective_date: date
    is_demo_data: bool
    _date = field_validator("effective_date", mode="before")(iso_date)

    @field_validator("rate")
    @classmethod
    def exact_rate(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9]{1,18}(\.[0-9]{1,6})?", value):
            raise ValueError(
                "Rate must be a nonnegative decimal with at most 18 integer and 6 fractional digits"
            )
        return value


class RateRead(BaseModel):
    id: UUID
    cost_code: str
    description: str
    category: Category
    unit: Unit
    unit_rate: str
    effective_date: date
    is_demo_data: bool
    source_row: int


class LibrarySummary(LibraryInput):
    model_config = ConfigDict(from_attributes=True)
    # Stored versions retain their own currency rules even after catalog updates.
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    _currency = field_validator("currency")(lambda value: value)
    id: UUID
    project_id: UUID
    ordinal: int
    created_at: datetime
    is_demo_data: bool
    source_hash: str
    currency_rules_version: str
    minor_units: int


class LibraryRead(LibrarySummary):
    items: list[RateRead]


class LibraryList(BaseModel):
    items: list[LibrarySummary]
    total: int
    offset: int
    limit: int


class MappingInput(StrictInput):
    quantity_id: UUID
    disposition: Literal["rate", "unpriced", "exclude"]
    rate_item_id: UUID | None = None
    reason: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def explicit_mapping(self):
        if (self.disposition == "rate") != (self.rate_item_id is not None):
            raise ValueError("Select a rate only for the rate disposition")
        return self


class AdditionsInput(StrictInput):
    allowance: str
    overhead: str
    contingency: str
    tax: str
    markup: str

    @field_validator("*")
    @classmethod
    def exact_percent(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4})?", value) or Decimal(value) > 1000:
            raise ValueError(
                "Explicit percentage must be between 0 and 1000 with at most 4 decimals"
            )
        return value


class EstimateInput(StrictInput):
    name: str = Field(min_length=1, max_length=200)
    model_version_id: UUID
    rate_library_id: UUID
    mappings: list[MappingInput] = Field(min_length=1, max_length=2000)
    additions: AdditionsInput

    @model_validator(mode="after")
    def unique_quantities(self):
        if len({m.quantity_id for m in self.mappings}) != len(self.mappings):
            raise ValueError(
                "Duplicate quantity mappings would double count; use one disposition per quantity"
            )
        return self


class CoverageRead(BaseModel):
    total: int
    priced: int
    unpriced: int
    unavailable: int
    excluded: int
    status: Literal["priced_scope", "incomplete"]


class AdditionRead(BaseModel):
    kind: str
    percent: str
    basis: Literal["priced_direct_subtotal"]
    unrounded_amount: str | None
    amount: str | None


class LineRead(BaseModel):
    id: UUID | None = None
    quantity_id: UUID
    element_id: UUID
    kind: str
    quantity: str | None
    unit: str
    quantity_method: str
    quantity_inputs: dict[str, str | int | None]
    quantity_source_type: str
    disposition: Literal["rate", "unpriced", "exclude"]
    status: Literal["priced", "unpriced", "unavailable", "excluded"]
    rate_item_id: UUID | None
    cost_code: str | None
    description: str | None
    category: Category | None
    unit_rate: str | None
    rate_source_row: int | None
    unrounded_amount: str | None
    amount: str | None
    method: str
    reason: str
    warnings: list[str]


class EstimateResult(BaseModel):
    model_version_id: UUID
    snapshot_id: UUID
    design_content_hash: str
    design_engine_version: str
    rate_library_id: UUID
    rate_source_hash: str
    rate_source: str
    rate_region: str
    rate_effective_date: date
    currency: str
    minor_units: int
    currency_rules_version: str
    is_demo_data: bool
    calculation_rules_version: str
    content_hash: str
    settings_snapshot: EstimateInput
    coverage: CoverageRead
    direct_subtotal: str | None
    additions: list[AdditionRead]
    priced_subtotal: str | None
    warnings: list[str]
    assumptions: list[str]
    exclusions: list[str]
    lines: list[LineRead]


class EstimateRead(EstimateResult):
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    created_at: datetime


class EstimateSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    name: str
    ordinal: int
    snapshot_id: UUID
    rate_library_id: UUID
    created_at: datetime


class EstimateList(BaseModel):
    items: list[EstimateSummary]
    total: int
    offset: int
    limit: int
