import os
import tempfile
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.core.db import DB
from app.models.storage import media_root

router = APIRouter(tags=["health"])


class LivenessRead(BaseModel):
    status: Literal["ok"]


class ReadinessRead(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: dict[str, Literal["ok", "unavailable"]]


@router.get("/health/live", response_model=LivenessRead)
async def live():
    return {"status": "ok"}


@router.get(
    "/health/ready",
    response_model=ReadinessRead,
    responses={503: {"model": ReadinessRead, "description": "Dependency unavailable"}},
)
async def ready(db: DB):
    checks = {}
    try:
        await db.execute(text("SELECT 1 FROM alembic_version"))
        checks["postgres"] = "ok"
    except Exception:
        checks["postgres"] = "unavailable"
    try:
        async with Redis.from_url(
            get_settings().redis_url, socket_timeout=2, socket_connect_timeout=2
        ) as redis:
            await redis.ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "unavailable"
    try:
        fd, path = tempfile.mkstemp(prefix=".health-", dir=media_root())
        os.close(fd)
        os.unlink(path)
        checks["media"] = "ok"
    except OSError:
        checks["media"] = "unavailable"
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        {"status": "ok" if healthy else "unavailable", "checks": checks},
        status_code=200 if healthy else 503,
    )
