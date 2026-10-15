import re
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

ENGINE_VERSION = "sitetwin-photo/1.0.0"
ReviewStatus = Literal["needs_review", "verified", "rejected"]


def safe_text(value):
    if any((ord(char) < 32 and char not in "\n\t") or ord(char) == 127 for char in value):
        raise ValueError("Use text, newlines and tabs only")
    return value


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    observed_at: AwareDatetime
    location: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    is_demo_data: StrictBool

    @field_validator("observed_at", mode="before")
    @classmethod
    def explicit_timestamp(cls, value):
        if not isinstance(value, (str, datetime)):
            raise ValueError("Use an ISO timestamp with an explicit timezone")
        if isinstance(value, str) and not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})", value
        ):
            raise ValueError("Use an ISO timestamp with an explicit timezone")
        return value

    @field_validator("location")
    @classmethod
    def single_line_location(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Location must be a single line of text")
        return value

    @field_validator("observed_at")
    @classmethod
    def utc_time(cls, value):
        return value.astimezone(UTC)

    _text = field_validator("location", "description")(safe_text)


class PhotoRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_filename: str
    source_media_type: Literal["image/jpeg", "image/png"]
    source_size_bytes: int = Field(ge=1, le=5 * 1024 * 1024)
    source_hash: str = Field(pattern="^[a-f0-9]{64}$")
    preview_media_type: Literal["image/png"] = "image/png"
    preview_size_bytes: int = Field(ge=1, le=32 * 1024 * 1024)
    preview_hash: str = Field(pattern="^[a-f0-9]{64}$")
    width: int = Field(ge=1, le=4096)
    height: int = Field(ge=1, le=4096)
    orientation_applied: bool

    @model_validator(mode="after")
    def bounded_pixels(self):
        if self.width * self.height > 12_000_000:
            raise ValueError("Photographs must not exceed 12 million pixels")
        return self


class ObservationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    project_id: UUID
    ordinal: int
    observed_at: datetime
    location: str
    description: str
    is_demo_data: bool
    actor_id: UUID
    actor_email: str
    actor_role: str
    created_at: datetime
    content_hash: str
    engine_version: str
    photo: PhotoRead
    review_status: ReviewStatus = "needs_review"
    latest_review_id: UUID | None = None


class ObservationList(BaseModel):
    items: list[ObservationRead]
    total: int
    offset: int
    limit: int


class SiteReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["comment", "verify", "reject"]
    comment: str = Field(min_length=1, max_length=2000)
    expected_review_id: UUID | None
    confirm_review: StrictBool = False
    _text = field_validator("comment")(safe_text)

    @model_validator(mode="after")
    def explicit_verification(self):
        if self.decision == "verify" and not self.confirm_review:
            raise ValueError("Verification requires explicit review confirmation")
        return self


class SiteReviewRead(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    id: UUID
    project_id: UUID
    observation_id: UUID
    ordinal: int
    actor_id: UUID
    actor_email: str
    actor_role: str
    decision: Literal["comment", "verify", "reject"]
    comment: str
    confirm_review: bool
    previous_review_id: UUID | None
    observation_hash: str
    previous_review_hash: str | None
    status_after: ReviewStatus
    engine_version: str
    content_hash: str
    created_at: datetime


class SiteReviewList(BaseModel):
    items: list[SiteReviewRead]
    total: int
    offset: int
    limit: int
