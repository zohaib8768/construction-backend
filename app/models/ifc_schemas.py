from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


class IfcUploadInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=500)
    is_demo_data: StrictBool
    idempotency_key: UUID

    @field_validator("name", "source")
    @classmethod
    def single_line(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Single-line text required")
        return value


class IfcJobRead(BaseModel):
    id: UUID
    project_id: UUID
    status: Literal["queued", "running", "completed", "failed"]
    attempt: int
    name: str
    source: str
    is_demo_data: bool
    filename: str
    size: int
    source_hash: str
    scan_status: Literal["not_scanned"]
    engine_version: str
    model_version_id: UUID | None
    error_code: str | None
    error_message: str | None
    warnings: list[str]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class IfcJobList(BaseModel):
    items: list[IfcJobRead]
    total: int
    offset: int
    limit: int


class IfcQuantityRead(BaseModel):
    id: UUID
    element_id: UUID
    element_key: str
    kind: str
    value: str | None
    unit: Literal["m", "m2", "m3", "each"]
    status: Literal["available", "unavailable"]
    source_type: Literal["ifc"]
    method: str
    inputs: dict[str, str | int | None]
    warnings: list[str]


class IfcElementRead(BaseModel):
    id: UUID
    key: str
    external_guid: str | None
    express_id: int
    element_type: str
    name: str
    storey: int | None
    geometry: dict
    source_type: Literal["ifc"]
    method: str
    inputs: dict
    properties: list[dict]


class IfcSnapshotRead(BaseModel):
    id: UUID
    model_version_id: UUID
    original_input: dict
    parameters: dict
    coordinate_system: Literal["ifc_world_z_up"]
    canonical_unit_system: Literal["SI"]
    engine_version: str
    content_hash: str
    assumptions: list[str]
    exclusions: list[str]
    elements: list[IfcElementRead]
    quantities: list[IfcQuantityRead]


class IfcModelSummary(BaseModel):
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)
    id: UUID
    project_id: UUID
    name: str
    ordinal: int
    parent_version_id: UUID | None
    source_type: Literal["ifc"]
    design_status: Literal["model_assisted"]
    created_at: datetime
    source: str
    schema_name: Literal["IFC4"] = Field(alias="schema")
    source_hash: str
    is_demo_data: bool
    import_job_id: UUID
    viewer_hash: str
    warnings: list[str]
    coverage: dict[str, int]


class IfcModelRead(IfcModelSummary):
    snapshot: IfcSnapshotRead


class IfcModelList(BaseModel):
    items: list[IfcModelSummary]
    total: int
    offset: int
    limit: int
