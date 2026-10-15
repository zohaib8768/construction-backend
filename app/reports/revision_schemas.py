from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from app.models.revision_schemas import ReviewStatus


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["comment", "request_changes", "approve"]
    comment: str = Field(min_length=1, max_length=2000)
    expected_review_id: UUID | None
    confirm_review: StrictBool

    @field_validator("comment")
    @classmethod
    def review_text(cls, value):
        if any((ord(char) < 32 and char not in "\n\t") or ord(char) == 127 for char in value):
            raise ValueError("Review comments may contain text, newlines and tabs only")
        return value

    @model_validator(mode="after")
    def explicit_approval(self):
        if self.decision == "approve" and not self.confirm_review:
            raise ValueError("Approval requires explicit review confirmation")
        return self


class ReviewRead(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    id: UUID
    project_id: UUID
    comparison_id: UUID
    ordinal: int
    actor_id: UUID
    actor_email: str
    actor_role: str
    decision: Literal["comment", "request_changes", "approve"]
    comment: str
    confirm_review: bool
    previous_review_id: UUID | None
    comparison_hash: str
    previous_review_hash: str | None
    status_after: ReviewStatus
    report_version: str
    content_hash: str
    created_at: datetime


class ReviewList(BaseModel):
    items: list[ReviewRead]
    total: int
    offset: int
    limit: int
