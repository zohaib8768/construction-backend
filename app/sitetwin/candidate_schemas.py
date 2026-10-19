"""Transient, explicitly consented visual review; never a registration or approval."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from app.assistant.schemas import ProviderTrace
from app.sitetwin.registration_schemas import (
    RegistrationNumber,
    SiteRegistrationCalibration,
    SiteRegistrationProvenance,
)


class SiteCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observation_id: UUID
    model_version_id: UUID
    calibration: SiteRegistrationCalibration
    element_ids: list[UUID] = Field(min_length=1, max_length=8)
    confirm_hosted_image_transfer: StrictBool

    @model_validator(mode="after")
    def confirmed(self):
        if not self.confirm_hosted_image_transfer:
            raise ValueError("Explicit consent to send the photo thumbnail to OpenAI is required")
        if len(set(self.element_ids)) != len(self.element_ids):
            raise ValueError("Select distinct IFC elements")
        return self


Appearance = Literal[
    "appearance_consistent", "appearance_inconsistent", "possible_obstruction", "uncertain"
]


class VisualAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_index: StrictInt = Field(ge=0, le=7)
    assessment: Appearance


class VisualPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessments: list[VisualAssessment] = Field(min_length=1, max_length=8)


class SiteCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    element_id: UUID
    ifc_class: str
    projected_bounds_px: list[RegistrationNumber] | None = Field(
        default=None, min_length=4, max_length=4
    )
    geometry_status: Literal[
        "sampled_visible", "sampled_occluded", "outside_image", "behind_camera", "unsupported"
    ]
    sampled_count: int = Field(ge=0, le=8)
    visible_sample_count: int = Field(ge=0, le=8)
    assessment: Appearance | Literal["not_assessed", "ambiguous"] = "not_assessed"


class SiteCandidatePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine_version: Literal["sitetwin-candidate-review/1.0.0"] = "sitetwin-candidate-review/1.0.0"
    observation_id: UUID
    model_version_id: UUID
    calibration: SiteRegistrationCalibration
    provenance: SiteRegistrationProvenance
    candidates: list[SiteCandidate] = Field(min_length=1, max_length=8)
    provider: ProviderTrace | None
    thumbnail_hash: str | None = Field(pattern="^[a-f0-9]{64}$")
    thumbnail_width: int | None = Field(ge=1, le=512)
    thumbnail_height: int | None = Field(ge=1, le=512)
    persisted: Literal[False] = False
    review_status: Literal["needs_review"] = "needs_review"
    limitations: list[str]
