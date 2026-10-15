from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from app.sitetwin.registration_schemas import (
    RegistrationNumber,
    RegistrationPixel,
    RegistrationVector3,
    SiteRegistrationCalibration,
    SiteRegistrationInput,
    SiteRegistrationPointInput,
    SiteRegistrationProvenance,
)


class SiteCornerReference(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=100)
    element_id: UUID
    vertex_index: StrictInt = Field(ge=0, le=249999)

    @field_validator("label")
    @classmethod
    def single_line(cls, value):
        return SiteRegistrationPointInput.single_line(value)


class SiteCornerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observation_id: UUID
    model_version_id: UUID
    calibration: SiteRegistrationCalibration
    points: list[SiteCornerReference] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def unique_points(self):
        return SiteRegistrationInput.unique_points(self)


class SiteCornerCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observed_pixel: RegistrationPixel
    response: RegistrationNumber = Field(ge=0.0001)
    distance_px: RegistrationNumber = Field(ge=0, le=12)
    shared_with_labels: list[str] = Field(max_length=23)


class SiteCornerPoint(SiteCornerReference):
    world_point_m: RegistrationVector3
    projected_pixel: RegistrationPixel | None
    status: Literal[
        "candidates", "no_features", "behind_camera", "outside_image", "border_unsupported"
    ]
    candidates: list[SiteCornerCandidate] = Field(max_length=8)
    truncated: bool


class SiteCornerParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_radius_px: Literal[12]
    min_response: Literal[0.0001]
    min_distance_px: Literal[3]
    max_candidates_per_point: Literal[8]


class SiteCornerPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine_version: Literal["sitetwin-corners/1.0.0"]
    calibration: SiteRegistrationCalibration
    provenance: SiteRegistrationProvenance
    parameters: SiteCornerParameters
    points: list[SiteCornerPoint] = Field(min_length=1, max_length=24)
    persisted: Literal[False] = False
    review_status: Literal["needs_review"] = "needs_review"
    limitations: list[str]
