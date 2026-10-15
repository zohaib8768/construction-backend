from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.quantities.schemas import QuantityRead

Length = Annotated[Decimal, Field(gt=0, le=10000, max_digits=9, decimal_places=4)]
Unit = Literal["m", "ft"]
FACTORS = {"m": Decimal("1"), "ft": Decimal("0.3048")}


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def no_boolean_dimensions(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not dimensions or storey counts")
        return value


class PlotInput(StrictInput):
    width: Length
    depth: Length
    unit: Unit


class BuildingInput(StrictInput):
    footprint_width: Length
    footprint_depth: Length
    storeys: Annotated[int, Field(strict=True, ge=1, le=8)]
    floor_to_floor_height: Length
    slab_thickness: Length | None = None
    unit: Unit
    template: Literal["rectangular"]

    @field_validator("template", mode="before")
    @classmethod
    def supported_template(cls, value):
        if value != "rectangular":
            raise ValueError("unsupported: only the rectangular massing template is available")
        return value


class ConceptInput(StrictInput):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    plot: PlotInput
    building: BuildingInput
    parent_version_id: UUID | None = None

    @model_validator(mode="after")
    def valid_geometry(self):
        p, b = self.plot, self.building
        pf, bf = FACTORS[p.unit], FACTORS[b.unit]
        for label, value in [
            ("plot width", p.width * pf),
            ("plot depth", p.depth * pf),
            ("footprint width", b.footprint_width * bf),
            ("footprint depth", b.footprint_depth * bf),
        ]:
            if not Decimal("0.1") <= value <= Decimal("1000"):
                raise ValueError(f"{label} must be between 0.1 and 1000 metres")
        if b.footprint_width * bf > p.width * pf or b.footprint_depth * bf > p.depth * pf:
            raise ValueError("Building footprint must fit within the plot in both dimensions")
        if not Decimal("0.1") <= b.floor_to_floor_height * bf <= Decimal("20"):
            raise ValueError("Floor-to-floor height must be between 0.1 and 20 metres")
        if b.slab_thickness is not None and b.slab_thickness > b.floor_to_floor_height:
            raise ValueError("Slab thickness cannot exceed floor-to-floor height")
        return self


class NormalizedParameters(BaseModel):
    plot_width_m: str
    plot_depth_m: str
    footprint_width_m: str
    footprint_depth_m: str
    storeys: int
    floor_height_m: str
    slab_thickness_m: str | None


class Geometry(BaseModel):
    primitive: Literal["box", "plane"]
    size_m: tuple[str, str, str]
    center_m: tuple[str, str, str]
    render: bool


class ElementRead(BaseModel):
    key: str
    element_type: Literal["plot", "building", "storey_massing", "slab"]
    name: str
    storey: int | None
    geometry: Geometry
    source_type: Literal["concept"] = "concept"
    method: str
    inputs: dict[str, str | int | None]
    id: UUID | None = None


class CanonicalDesign(BaseModel):
    engine_version: str
    coordinate_system: Literal["local_x_width_y_up_z_depth"]
    canonical_unit_system: Literal["SI"]
    design_status: Literal["conceptual"]
    parameters: NormalizedParameters
    elements: list[ElementRead]
    quantities: list[QuantityRead]
    assumptions: list[str]
    exclusions: list[str]


class DesignPreview(CanonicalDesign):
    content_hash: str


class VersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    name: str
    ordinal: int
    parent_version_id: UUID | None
    source_type: Literal["concept"]
    design_status: Literal["conceptual"]
    created_at: datetime


class VersionList(BaseModel):
    items: list[VersionRead]
    total: int
    offset: int
    limit: int


class SnapshotRead(DesignPreview):
    id: UUID
    model_version_id: UUID
    original_input: ConceptInput


class ConceptRead(VersionRead):
    snapshot: SnapshotRead
