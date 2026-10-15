from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from app.sitetwin.registration_schemas import (
    RegistrationNumber,
    SiteRegistrationCalibration,
    SiteRegistrationInput,
    SiteRegistrationPointInput,
    SiteRegistrationProvenance,
    SiteRegistrationResult,
)
from app.sitetwin.schemas import safe_text


class PoseIntrinsics(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model: Literal["rectified_pinhole"]
    fx_px: RegistrationNumber = Field(gt=0, le=100000)
    fy_px: RegistrationNumber = Field(gt=0, le=100000)
    cx_px: RegistrationNumber = Field(ge=0, le=100000)
    cy_px: RegistrationNumber = Field(ge=0, le=100000)
    provenance: str = Field(min_length=1, max_length=1700)
    confirm_preview_coordinates: StrictBool
    _text = field_validator("provenance")(safe_text)

    @model_validator(mode="after")
    def confirmed(self):
        if not self.confirm_preview_coordinates:
            raise ValueError(
                "Confirm intrinsics and labels describe the canonical rectified preview"
            )
        return self


class SitePoseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observation_id: UUID
    model_version_id: UUID
    intrinsics: PoseIntrinsics
    points: list[SiteRegistrationPointInput] = Field(min_length=6, max_length=24)

    @model_validator(mode="after")
    def unique_points(self):
        SiteRegistrationInput.unique_points(self)
        return self


class PoseDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world_spread_ratio: RegistrationNumber = Field(gt=0, le=1)
    image_spread_ratio: RegistrationNumber = Field(gt=0, le=1)
    design_rank_ratio: RegistrationNumber = Field(gt=0, le=1)
    nullspace_gap: RegistrationNumber = Field(ge=10)


class SitePosePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine_version: Literal["sitetwin-pose-dlt/1.0.0"]
    calibration: SiteRegistrationCalibration
    result: SiteRegistrationResult
    provenance: SiteRegistrationProvenance
    fit_point_count: int = Field(ge=6, le=24)
    diagnostics: PoseDiagnostics
    persisted: Literal[False] = False
    review_status: Literal["needs_review"] = "needs_review"
    limitations: list[str]
