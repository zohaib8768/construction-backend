from pydantic import BaseModel


class ErrorRead(BaseModel):
    code: str
    message: str
    details: list[dict] | None = None
    request_id: str
