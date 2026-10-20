from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationInput(StrictInput):
    title: str = Field(default="Project conversation", min_length=1, max_length=120)
    project_id: UUID | None = None


class ContextInput(StrictInput):
    project_id: UUID | None


class RenameInput(StrictInput):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class MessageInput(StrictInput):
    client_request_id: UUID
    text: str = Field(min_length=1, max_length=4000)


class ToolInput(StrictInput):
    client_request_id: UUID
    tool: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ConfirmInput(StrictInput):
    input_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: StrictBool
    acknowledgements: list[str] = Field(default_factory=list, max_length=50)


class AgentPlan(StrictInput):
    decision: Literal["inspect", "tool", "project", "ask", "finish", "unsupported"]
    tool: str | None
    arguments_json: str | None = Field(max_length=16000)
    guidance: str | None = Field(max_length=1200)
    fact_indexes: list[Annotated[int, Field(ge=0, le=63)]] = Field(max_length=12)


class AgentRead(BaseModel):
    id: UUID
    title: str
    project_id: UUID | None
    revision: int
    busy: bool
    events: list[dict[str, Any]]
    attachments: list[dict[str, Any]]


class ConversationList(BaseModel):
    items: list[dict[str, Any]]
    total: int


class CatalogRead(BaseModel):
    tools: list[dict[str, Any]]
    exclusions: list[str]


class DeletedRead(BaseModel):
    deleted: Literal[True]
    result: dict[str, Any]


class AttachmentRead(BaseModel):
    id: UUID
    name: str
    content_type: str
    size: int
    sha256: str
