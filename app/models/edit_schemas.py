"""Only one supported native placement operation; no model supplied authoring."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

ENGINE_VERSION = "ifc-column-translation/1.0.0"
Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Metres = Annotated[float, Field(strict=True, ge=-10, le=10, allow_inf_nan=False)]


class EditInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    element_id: UUID
    source_hash: Hash
    translation_m: tuple[Metres, Metres, Metres]

    @model_validator(mode="after")
    def nonzero(self):
        if max(abs(value) for value in self.translation_m) < 0.0001:
            raise ValueError("Translation must move at least one axis by 0.0001 metres")
        return self


class EditApply(EditInput):
    expected_output_hash: Hash
    expected_proof_hash: Hash
    confirm_human_review: StrictBool
    reason: str = Field(min_length=1, max_length=1000)
    idempotency_key: UUID

    @field_validator("reason")
    @classmethod
    def plain_reason(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Provide a single-line review reason")
        return value

    @model_validator(mode="after")
    def reviewed(self):
        if not self.confirm_human_review:
            raise ValueError("Explicit human review confirmation required")
        return self


class EditPreview(BaseModel):
    status: Literal["validated", "unsupported"]
    reason: str | None
    engine_version: Literal["ifc-column-translation/1.0.0"] = ENGINE_VERSION
    source_model_version_id: UUID
    element_id: UUID
    source_hash: Hash
    snapshot_hash: Hash
    translation_m: tuple[float, float, float]
    output_hash: Hash | None
    validation: dict
    proof_hash: Hash | None
    review_status: Literal["needs_review"] = "needs_review"
    persisted: Literal[False] = False
