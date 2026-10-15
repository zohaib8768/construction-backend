from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.design.schemas import ConceptInput

SourceKind = Literal["project", "model", "estimate", "schedule", "scenario"]
BriefKey = Literal[
    "name",
    "plot_width",
    "plot_depth",
    "plot_unit",
    "footprint_width",
    "footprint_depth",
    "storeys",
    "floor_to_floor_height",
    "slab_thickness",
    "building_unit",
    "template",
    "building_use",
]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceSelection(StrictInput):
    kind: SourceKind
    id: UUID | None

    @model_validator(mode="after")
    def explicit_source(self):
        if (self.kind == "project") != (self.id is None):
            raise ValueError(
                "Project source requires null ID; versioned sources require an explicit ID"
            )
        return self


class Citation(StrictInput):
    kind: Literal[
        "project",
        "model",
        "quantity",
        "estimate",
        "estimate_line",
        "schedule",
        "schedule_activity",
        "scenario",
    ]
    id: UUID
    field: str = Field(min_length=1, max_length=300, pattern=r"^/")
    url: str = Field(min_length=1, max_length=500, pattern=r"^/projects/")
    source_hash: str | None

    @field_validator("url")
    @classmethod
    def local_link(cls, value):
        if "\\" in value or any(ord(char) < 32 for char in value) or "//" in value:
            raise ValueError("Citation links must be vetted local project paths")
        return value


class EvidenceFact(StrictInput):
    id: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=160)
    value: str | bool | None
    unit: str | None
    status: Literal["observed", "derived", "assumed", "unavailable"]
    method: str = Field(min_length=1, max_length=240)
    citation: Citation


class EvidenceBundle(StrictInput):
    source: SourceSelection
    facts: list[EvidenceFact] = Field(max_length=64)
    warnings: list[str]
    truncated: bool
    evidence_hash: str
    tool_version: str


class AssistantInput(StrictInput):
    question: str = Field(min_length=1, max_length=2000)
    source: SourceSelection


class StructuredAnswerPlan(StrictInput):
    intent: Literal[
        "overview",
        "cost_change",
        "cost_coverage",
        "schedule",
        "quantities",
        "missing_inputs",
        "unsupported",
    ]
    fact_ids: list[str] = Field(max_length=12)
    limitation: Literal["none", "missing_data", "unsupported"]

    @model_validator(mode="after")
    def unique_facts(self):
        if len(set(self.fact_ids)) != len(self.fact_ids) or any(
            not 1 <= len(item) <= 100 for item in self.fact_ids
        ):
            raise ValueError("Unique bounded fact IDs required")
        return self


class BriefInput(StrictInput):
    brief: str = Field(min_length=1, max_length=4000)


class BriefField(StrictInput):
    value: str = Field(min_length=1, max_length=256)
    quote: str = Field(min_length=1, max_length=256)


class PlannedBriefField(BriefField):
    field: BriefKey


class StructuredBriefPlan(StrictInput):
    fields: list[PlannedBriefField] = Field(max_length=12)

    @model_validator(mode="after")
    def unique_fields(self):
        if len({item.field for item in self.fields}) != len(self.fields):
            raise ValueError("One sourced proposal per brief field")
        return self


class BriefDraft(StrictInput):
    fields: dict[BriefKey, BriefField]
    missing_fields: list[BriefKey]
    warnings: list[str]
    conceptual_only: Literal[True]
    candidate: ConceptInput | None


class ProviderTrace(StrictInput):
    provider: Literal["openai", "ollama"]
    model: str
    model_digest: str | None
    server_version: str | None
    prompt_version: str
    options: dict
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int = Field(ge=0)


class AssistantRead(StrictInput):
    id: UUID
    project_id: UUID
    kind: Literal["answer", "brief"]
    question: str
    source: SourceSelection | None
    answer: str | None
    claims: list[EvidenceFact]
    evidence: EvidenceBundle | None
    brief: BriefDraft | None
    provider: ProviderTrace
    warnings: list[str]
    created_at: datetime


class AssistantList(StrictInput):
    items: list[AssistantRead]
    total: int
    offset: int
    limit: int


class AssistantStatus(StrictInput):
    enabled: bool
    available: bool
    provider: Literal["openai", "ollama"]
    model: str
    message: str
