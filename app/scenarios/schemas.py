import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_serializer,
    model_validator,
)

from app.design.schemas import ConceptRead, DesignPreview
from app.estimating.schemas import EstimateRead, EstimateResult, LibraryRead
from app.scheduling.schemas import GraphRead, ScheduleRead, ScheduleResult


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*")
    @classmethod
    def no_controls(cls, value):
        if isinstance(value, str) and any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Single-line text without control characters required")
        return value


class BaselineInput(StrictInput):
    name: str = Field(min_length=1, max_length=200)
    model_version_id: UUID
    estimate_id: UUID
    schedule_run_id: UUID


class DimensionChange(StrictInput):
    operation: Literal["concept_dimension_update"]
    footprint_width: str | None = None
    footprint_depth: str | None = None
    storeys: StrictInt | None = Field(default=None, ge=1, le=8)
    floor_to_floor_height: str | None = None
    slab_thickness: str | None = None
    unit: Literal["m", "ft"]
    reason: str = Field(min_length=1, max_length=500)

    @model_serializer(mode="wrap")
    def serialize_patch(self, handler):
        # Only the patch omits absent fields. Null quantities, costs and dates
        # elsewhere remain semantic missing values in saved and exported results.
        return {key: value for key, value in handler(self).items() if value is not None}

    @field_validator(
        "footprint_width", "footprint_depth", "floor_to_floor_height", "slab_thickness"
    )
    @classmethod
    def length(cls, value):
        if value is not None and (
            not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,4})?", value) or not 0 < Decimal(value) <= 10000
        ):
            raise ValueError("Positive explicit decimal string, at most four fractional places")
        return value

    @model_validator(mode="after")
    def patch(self):
        fields = {
            "footprint_width",
            "footprint_depth",
            "storeys",
            "floor_to_floor_height",
            "slab_thickness",
        }
        if not any(getattr(self, key) is not None for key in fields):
            raise ValueError("Select at least one supported dimension")
        if any(key in self.model_fields_set and getattr(self, key) is None for key in fields):
            raise ValueError("Explicit null dimension updates are unsupported")
        return self


class RateChange(StrictInput):
    operation: Literal["rate_override"]
    rate_item_id: UUID
    unit_rate: str
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("unit_rate")
    @classmethod
    def rate(cls, value):
        if not re.fullmatch(r"[0-9]{1,18}(\.[0-9]{1,6})?", value):
            raise ValueError(
                "Explicit nonnegative decimal string, at most 18 integer/6 fractional places"
            )
        return value


class DurationChange(StrictInput):
    operation: Literal["activity_duration_override"]
    activity_id: UUID
    duration_workdays: StrictInt = Field(ge=0, le=10000)
    reason: str = Field(min_length=1, max_length=500)


Change = Annotated[DimensionChange | RateChange | DurationChange, Field(discriminator="operation")]


class ScenarioInput(StrictInput):
    name: str = Field(min_length=1, max_length=200)
    baseline_id: UUID
    changes: list[Change] = Field(max_length=20)

    @field_validator("changes", mode="before")
    @classmethod
    def supported(cls, value):
        allowed = {"concept_dimension_update", "rate_override", "activity_duration_override"}
        if isinstance(value, list) and any(
            isinstance(change, dict) and change.get("operation") not in allowed for change in value
        ):
            raise ValueError(
                "unsupported: only concept dimensions, rate and activity duration operations are available"
            )
        return value

    @model_validator(mode="after")
    def unique_targets(self):
        targets = [
            (
                c.operation,
                str(c.rate_item_id)
                if isinstance(c, RateChange)
                else str(c.activity_id)
                if isinstance(c, DurationChange)
                else "concept",
            )
            for c in self.changes
        ]
        if len(set(targets)) != len(targets):
            raise ValueError("One change per target; combine concept dimensions in one patch")
        return self


class BaselineRead(BaseModel):
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    created_at: datetime
    model_version_id: UUID
    estimate_id: UUID
    schedule_run_id: UUID
    content_hash: str
    engine_version: str
    project_context: dict
    concept: ConceptRead
    estimate: EstimateRead
    schedule: ScheduleRead
    library: LibraryRead
    graph: GraphRead


class BaselineSummary(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    created_at: datetime
    model_version_id: UUID
    estimate_id: UUID
    schedule_run_id: UUID
    content_hash: str
    engine_version: str


class BaselineList(BaseModel):
    items: list[BaselineSummary]
    total: int
    offset: int
    limit: int


class Metric(BaseModel):
    key: str
    category: Literal["quantity", "cost", "schedule"]
    label: str
    unit: str
    baseline: str | None
    proposed: str | None
    delta: str | None
    percent_change: str | None
    status: Literal["available", "unavailable"]
    percentage_status: Literal["available", "not_applicable", "unavailable"]
    method: str
    evidence: dict
    warnings: list[str]


class ScenarioResult(BaseModel):
    baseline: BaselineRead
    changes: list[Change]
    proposed_concept: DesignPreview
    proposed_estimate: EstimateResult
    proposed_schedule: ScheduleResult
    metrics: list[Metric]
    top_cost_contributors: list[Metric]
    top_schedule_contributors: list[Metric]
    added_element_keys: list[str]
    removed_element_keys: list[str]
    warnings: list[str]
    assumptions: list[str]
    exclusions: list[str]
    status: Literal["compared", "needs_review"]
    engine_version: str
    report_version: str
    content_hash: str


class ScenarioRead(ScenarioResult):
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    created_at: datetime
    baseline_id: UUID


class ScenarioSummary(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    created_at: datetime
    baseline_id: UUID
    engine_version: str
    content_hash: str


class ScenarioList(BaseModel):
    items: list[ScenarioSummary]
    total: int
    offset: int
    limit: int
