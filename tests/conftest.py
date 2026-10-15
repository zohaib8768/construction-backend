import os
import subprocess

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text

if not os.environ.get("DATABASE_URL", "").rsplit("/", 1)[-1].endswith("_test"):
    raise RuntimeError("Tests require an isolated DATABASE_URL ending in _test")

from app.core.config import get_settings  # noqa: E402
from app.core.db import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrations():
    # Exercise the actual revision, including reversible rollback, before API tests.
    for args in [("upgrade", "head"), ("downgrade", "base"), ("upgrade", "head"), ("check",)]:
        subprocess.run(["alembic", *args], check=True)


@pytest_asyncio.fixture(autouse=True)
async def clean_database(tmp_path):
    async with Redis.from_url(get_settings().redis_url) as redis:
        await redis.delete("auth-attempts:127.0.0.1")
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE assets, audit_events, project_memberships, projects, sessions, "
                "memberships, users, organizations CASCADE"
            )
        )
    settings = get_settings()
    previous = settings.media_root
    settings.media_root = tmp_path / "media"
    yield
    settings.media_root = previous


def new_client():
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": "http://localhost:3000"},
    )


@pytest_asyncio.fixture
async def client():
    async with new_client() as client:
        yield client


@pytest_asyncio.fixture(scope="session", autouse=True)
async def shutdown_engine():
    yield
    await engine.dispose()


async def register(client, email="owner@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "correct-horse-battery",
            "organization_name": "Builders",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def write(client, method, path, **kwargs):
    return await client.request(
        method, path, headers={"X-CSRF-Token": client.cookies.get("csrf", "")}, **kwargs
    )


PROJECT = {
    "name": "Office",
    "currency": "PKR",
    "region": "Pakistan",
    "timezone": "Asia/Karachi",
    "unit_preferences": "SI",
    "calendar": {"working_weekdays": [0, 1, 2, 3, 4], "hours_per_day": 8},
}


async def create_project(client, **changes):
    response = await write(client, "POST", "/api/v1/projects/", json={**PROJECT, **changes})
    assert response.status_code == 201, response.text
    return response.json()
