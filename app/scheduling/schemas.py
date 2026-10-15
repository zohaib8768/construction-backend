import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def no_controls(cls, value):
        if isinstance(value, str) and any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Single-line text required")
        return value


def iso_date(value):
    if not isinstance(value, date) and (
        not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
    ):
        raise ValueError("Use YYYY-MM-DD")
    return value


class ImportInput(Input):
    name: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=500)
    is_demo_data: StrictBool


class ActivityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    key: str
    name: str
    duration_workdays: int | None
    source_row: int


class EdgeRead(BaseModel):
    predecessor: str
    successor: str
    relationship: Literal["FS"] = "FS"
    lag_workdays: Literal[0] = 0
    source_row: int


class GraphSummary(ImportInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    ordinal: int
    created_at: datetime
    activities_hash: str
    dependencies_hash: str


class GraphRead(GraphSummary):
    activities: list[ActivityRead]
    dependencies: list[EdgeRead]


class GraphList(BaseModel):
    items: list[GraphSummary]
    total: int
    offset: int
    limit: int


class CalendarInput(Input):
    name: str = Field(min_length=1, max_length=200)
    working_weekdays: list[StrictInt] = Field(min_length=1, max_length=7)
    hours_per_day: StrictInt = Field(ge=1, le=24)
    holidays: list[date] = Field(max_length=366)
    timezone: str = Field(min_length=1, max_length=100)

    @field_validator("holidays", mode="before")
    @classmethod
    def dates(cls, value):
        if not isinstance(value, list):
            raise ValueError("Explicit holiday list required")
        return [iso_date(v) for v in value]

    @field_validator("timezone")
    @classmethod
    def zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use an IANA timezone") from exc
        return value

    @model_validator(mode="after")
    def canonical(self):
        if len(set(self.working_weekdays)) != len(self.working_weekdays) or any(
            d < 0 or d > 6 for d in self.working_weekdays
        ):
            raise ValueError("Unique weekdays 0 (Monday) through 6 (Sunday) required")
        if len(set(self.holidays)) != len(self.holidays):
            raise ValueError("Duplicate holidays")
        self.working_weekdays.sort()
        self.holidays.sort()
        return self


class CalendarRead(CalendarInput):
    id: UUID
    project_id: UUID
    ordinal: int
    created_at: datetime
    content_hash: str


class CalendarList(BaseModel):
    items: list[CalendarRead]
    total: int
    offset: int
    limit: int


class DurationMapping(Input):
    activity_id: UUID
    quantity_id: UUID
    daily_productivity: str
    unit: Literal["m", "m2", "m3", "kg", "h", "each"]
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("daily_productivity")
    @classmethod
    def rate(cls, value):
        if not re.fullmatch(r"[0-9]{1,18}(\.[0-9]{1,6})?", value) or Decimal(value) <= 0:
            raise ValueError("Positive decimal: at most 18 integer and 6 fractional digits")
        return value


class ScheduleInput(Input):
    name: str = Field(min_length=1, max_length=200)
    activity_version_id: UUID
    calendar_id: UUID
    start_date: date
    model_version_id: UUID | None = None
    duration_mappings: list[DurationMapping] = Field(max_length=500)
    _date = field_validator("start_date", mode="before")(iso_date)

    @model_validator(mode="after")
    def mappings(self):
        if not 1900 <= self.start_date.year <= 2100:
            raise ValueError("Start date must be in 1900–2100")
        if len({m.activity_id for m in self.duration_mappings}) != len(self.duration_mappings):
            raise ValueError("One duration mapping per activity")
        if self.duration_mappings and self.model_version_id is None:
            raise ValueError("Quantity mappings require a model version")
        return self


class ScheduleLineRead(BaseModel):
    activity_id: UUID
    key: str
    name: str
    source_row: int
    predecessors: list[str]
    duration_workdays: int | None
    duration_method: Literal["fixed_csv", "quantity_productivity_ceiling", "unavailable"]
    quantity_id: UUID | None = None
    evidence: dict
    earliest_start: int | None = None
    earliest_finish: int | None = None
    latest_start: int | None = None
    latest_finish: int | None = None
    total_float: int | None = None
    critical: bool | None = None
    start_date: date | None = None
    finish_date: date | None = None
    warnings: list[str]


class ScheduleResult(BaseModel):
    activity_version_id: UUID
    calendar_id: UUID
    model_version_id: UUID | None
    snapshot_id: UUID | None
    design_content_hash: str | None
    design_engine_version: str | None
    activities_hash: str
    dependencies_hash: str
    activity_source: str
    is_demo_data: bool
    calendar_snapshot: CalendarRead
    settings_snapshot: ScheduleInput
    engine_version: str
    content_hash: str
    status: Literal["complete", "incomplete"]
    project_duration_workdays: int | None
    effective_start_date: date | None
    project_finish_date: date | None
    critical_activities: list[str]
    critical_dependencies: list[EdgeRead]
    dependencies: list[EdgeRead]
    lines: list[ScheduleLineRead]
    warnings: list[str]
    assumptions: list[str]
    exclusions: list[str]


class ScheduleRead(ScheduleResult):
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    created_at: datetime


class ScheduleSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    ordinal: int
    name: str
    activity_version_id: UUID
    calendar_id: UUID
    engine_version: str
    content_hash: str
    created_at: datetime


class ScheduleList(BaseModel):
    items: list[ScheduleSummary]
    total: int
    offset: int
    limit: int
