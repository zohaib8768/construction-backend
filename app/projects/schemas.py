from datetime import datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.currencies import MINOR_UNITS, validate_currency

ProjectRole = Literal["manager", "editor", "viewer", "reviewer"]


class Calendar(BaseModel):
    model_config = ConfigDict(extra="forbid")
    working_weekdays: list[int] = Field(min_length=1, max_length=7)
    hours_per_day: int = Field(ge=1, le=24)

    @field_validator("working_weekdays")
    @classmethod
    def valid_days(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value) or any(day < 0 or day > 6 for day in value):
            raise ValueError("Use unique weekday numbers 0 (Monday) through 6 (Sunday)")
        return sorted(value)


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    currency: str = Field(pattern=r"^[A-Z]{3}$", json_schema_extra={"enum": sorted(MINOR_UNITS)})
    region: str = Field(min_length=1, max_length=100)
    timezone: str = Field(min_length=1, max_length=100)
    unit_preferences: Literal["SI", "imperial"]
    calendar: Calendar
    status: Literal["active", "archived"] = "active"

    _currency = field_validator("currency")(validate_currency)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use a valid IANA timezone") from exc
        return value


class ProjectRead(ProjectInput):
    model_config = ConfigDict(from_attributes=True)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    id: UUID
    organization_id: UUID
    created_at: datetime
    role: str

    # P00 accepted arbitrary three-letter codes. Keep legacy projects readable
    # so an authorized editor can correct their currency before importing rates.
    _currency = field_validator("currency")(lambda value: value)


class ProjectList(BaseModel):
    items: list[ProjectRead]
    total: int
    offset: int
    limit: int


class AssignMember(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID
    role: ProjectRole


class ProjectMemberRead(AssignMember):
    email: str
