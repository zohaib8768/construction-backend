from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.sitetwin.corner_schemas import SiteCornerInput, SiteCornerReference
from app.sitetwin.registration_schemas import (
    RegistrationNumber,
    RegistrationPixel,
    RegistrationVector3,
    SiteRegistrationCalibration,
    SiteRegistrationProvenance,
)


class SiteMatchInput(SiteCornerInput):
    reference_registration_id: UUID


class SiteMatchReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    registration_id: UUID
    registration_hash: str = Field(pattern="^[a-f0-9]{64}$")
    review_id: UUID
    review_hash: str = Field(pattern="^[a-f0-9]{64}$")
    observation_id: UUID
    provenance: SiteRegistrationProvenance


class SiteMatchPoint(SiteCornerReference):
    world_point_m: RegistrationVector3
    reference_pixel: RegistrationPixel
    projected_pixel: RegistrationPixel | None
    observed_pixel: RegistrationPixel | None
    best_pixel: RegistrationPixel | None
    correlation: RegistrationNumber | None
    alternative_correlation: RegistrationNumber | None
    peak_gap: RegistrationNumber | None
    sampling_scale: Literal[0.8, 1.0, 1.25] | None
    sampling_angle_deg: Literal[-15, 0, 15] | None
    shared_with_labels: list[str]
    status: Literal[
        "proposed",
        "weak_match",
        "ambiguous",
        "conflict",
        "search_boundary",
        "reference_border_unsupported",
        "reference_low_texture",
        "target_low_texture",
        "border_unsupported",
        "behind_camera",
        "outside_image",
    ]


class SiteMatchParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patch_size_px: Literal[15]
    search_radius_px: Literal[12]
    min_stddev: Literal[0.02]
    min_correlation: Literal[0.85]
    min_peak_gap: Literal[0.05]
    peak_separation_px: Literal[3]
    boundary_distance_px: Literal[11]
    reference_sampling_scales: tuple[Literal[0.8], Literal[1.0], Literal[1.25]]
    reference_sampling_angles_deg: tuple[Literal[-15], Literal[0], Literal[15]]


class SiteMatchPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine_version: Literal["sitetwin-patch-match/2.0.0"]
    calibration: SiteRegistrationCalibration
    provenance: SiteRegistrationProvenance
    reference: SiteMatchReference
    parameters: SiteMatchParameters
    points: list[SiteMatchPoint] = Field(min_length=1, max_length=24)
    persisted: Literal[False] = False
    review_status: Literal["needs_review"] = "needs_review"
    limitations: list[str]
