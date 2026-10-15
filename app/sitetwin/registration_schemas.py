from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from app.sitetwin.schemas import safe_text

RegistrationNumber = Annotated[float, Field(strict=True, allow_inf_nan=False)]
RegistrationVector3 = Annotated[list[RegistrationNumber], Field(min_length=3, max_length=3)]
RegistrationPixel = Annotated[list[RegistrationNumber], Field(min_length=2, max_length=2)]
RegistrationStatus = Literal["needs_review", "verified", "rejected"]


class SiteRegistrationCalibration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model: Literal["rectified_pinhole"]
    fx_px: RegistrationNumber = Field(gt=0, le=100000)
    fy_px: RegistrationNumber = Field(gt=0, le=100000)
    cx_px: RegistrationNumber = Field(ge=0, le=100000)
    cy_px: RegistrationNumber = Field(ge=0, le=100000)
    rotation_world_to_camera: Annotated[
        list[RegistrationVector3], Field(min_length=3, max_length=3)
    ]
    translation_world_to_camera_m: RegistrationVector3
    provenance: str = Field(min_length=1, max_length=2000)
    confirm_preview_coordinates: StrictBool
    _text = field_validator("provenance")(safe_text)

    @model_validator(mode="after")
    def confirmed(self):
        if not self.confirm_preview_coordinates:
            raise ValueError("Explicit confirmation of canonical preview coordinates is required")
        return self


class SiteRegistrationPointInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=100)
    element_id: UUID
    vertex_index: StrictInt = Field(ge=0, le=249999)
    observed_pixel: RegistrationPixel

    @field_validator("label")
    @classmethod
    def single_line(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Use single-line text")
        return value


class SiteRegistrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    observation_id: UUID
    model_version_id: UUID
    name: str = Field(min_length=1, max_length=200)
    calibration: SiteRegistrationCalibration
    points: list[SiteRegistrationPointInput] = Field(min_length=4, max_length=24)

    @field_validator("name")
    @classmethod
    def single_line(cls, value):
        return SiteRegistrationPointInput.single_line(value)

    @model_validator(mode="after")
    def unique_points(self):
        if len({point.label for point in self.points}) != len(self.points):
            raise ValueError("Point labels must be unique")
        if len({(point.element_id, point.vertex_index) for point in self.points}) != len(
            self.points
        ):
            raise ValueError("Selected element vertices must be unique")
        return self


class SiteRegistrationProjectedPoint(SiteRegistrationPointInput):
    world_point_m: RegistrationVector3
    camera_point_m: RegistrationVector3
    projected_pixel: RegistrationPixel | None
    residual_px: Annotated[RegistrationNumber, Field(ge=0)] | None
    status: Literal["projected", "outside_image", "behind_camera"]


class SiteRegistrationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    points: list[SiteRegistrationProjectedPoint] = Field(min_length=4, max_length=24)
    rmse_px: Annotated[RegistrationNumber, Field(ge=0)] | None
    max_residual_px: Annotated[RegistrationNumber, Field(ge=0)] | None
    projected_count: int = Field(ge=0, le=24)
    unsupported_count: int = Field(ge=0, le=24)

    @model_validator(mode="after")
    def consistent_coverage(self):
        if len({point.label for point in self.points}) != len(self.points) or len(
            {(point.element_id, point.vertex_index) for point in self.points}
        ) != len(self.points):
            raise ValueError("Frozen point labels and canonical element vertices must be unique")
        count = sum(point.status == "projected" for point in self.points)
        if self.projected_count != count or self.unsupported_count != len(self.points) - count:
            raise ValueError("Projection counts must match the retained point statuses")
        if self.unsupported_count and (
            self.rmse_px is not None or self.max_residual_px is not None
        ):
            raise ValueError("Incomplete projections must retain unavailable aggregate residuals")
        if not self.unsupported_count and (self.rmse_px is None or self.max_residual_px is None):
            raise ValueError("Complete projections require aggregate residuals")
        for point in self.points:
            missing = (point.projected_pixel is None, point.residual_px is None)
            if missing != ((True, True) if point.status == "behind_camera" else (False, False)):
                raise ValueError("Point missingness must match its projection status")
        return self


class SiteRegistrationProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observation_hash: str = Field(pattern="^[a-f0-9]{64}$")
    photo_source_hash: str = Field(pattern="^[a-f0-9]{64}$")
    photo_preview_hash: str = Field(pattern="^[a-f0-9]{64}$")
    image_width: int = Field(ge=1, le=4096)
    image_height: int = Field(ge=1, le=4096)
    snapshot_id: UUID
    snapshot_hash: str = Field(pattern="^[a-f0-9]{64}$")
    ifc_source_hash: str = Field(pattern="^[a-f0-9]{64}$")
    viewer_hash: str = Field(pattern="^[a-f0-9]{64}$")
    photo_is_demo_data: bool
    model_is_demo_data: bool


class SiteRegistrationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    project_id: UUID
    ordinal: int
    observation_id: UUID
    model_version_id: UUID
    name: str
    actor_id: UUID
    actor_email: str
    actor_role: str
    created_at: datetime
    engine_version: str
    content_hash: str
    calibration: SiteRegistrationCalibration
    result: SiteRegistrationResult
    provenance: SiteRegistrationProvenance
    review_status: RegistrationStatus = "needs_review"
    latest_review_id: UUID | None = None


class SiteRegistrationList(BaseModel):
    items: list[SiteRegistrationRead]
    total: int
    offset: int
    limit: int


class SiteRegistrationReferenceVertex(BaseModel):
    vertex_index: int
    world_point_m: RegistrationVector3


class SiteRegistrationReferenceVertices(BaseModel):
    model_version_id: UUID
    snapshot_id: UUID
    snapshot_hash: str
    ifc_source_hash: str
    viewer_hash: str
    element_id: UUID
    element_key: str
    total: int
    offset: int
    limit: int
    items: list[SiteRegistrationReferenceVertex]


class SiteRegistrationReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["comment", "verify", "reject"]
    comment: str = Field(min_length=1, max_length=2000)
    expected_review_id: UUID | None
    confirm_review: StrictBool = False
    _text = field_validator("comment")(safe_text)

    @model_validator(mode="after")
    def confirmed(self):
        if self.decision == "verify" and not self.confirm_review:
            raise ValueError("Verification requires explicit human confirmation")
        return self


class SiteRegistrationReviewRead(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    id: UUID
    project_id: UUID
    registration_id: UUID
    ordinal: int
    actor_id: UUID
    actor_email: str
    actor_role: str
    decision: Literal["comment", "verify", "reject"]
    comment: str
    confirm_review: bool
    previous_review_id: UUID | None
    registration_hash: str
    previous_review_hash: str | None
    status_after: RegistrationStatus
    engine_version: str
    content_hash: str
    created_at: datetime


class SiteRegistrationReviewList(BaseModel):
    items: list[SiteRegistrationReviewRead]
    total: int
    offset: int
    limit: int
