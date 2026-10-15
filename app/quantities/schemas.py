from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class QuantityResult(BaseModel):
    kind: str
    value: str | None
    unit: Literal["m2", "m3"]
    status: Literal["available", "unavailable"]
    method: str
    inputs: dict[str, str | int | None]
    warnings: list[str]


class QuantityRead(QuantityResult):
    source_type: Literal["concept"] = "concept"
    element_key: str
    element_id: UUID | None = None
    id: UUID | None = None
