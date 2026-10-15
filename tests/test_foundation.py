import hashlib
import os
import subprocess
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.accounts.models import Session, User
from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.db import session_factory
from app.models.models import Asset
from app.models.storage import asset_path
from tests.conftest import PROJECT, create_project, new_client, register, write


async def test_login_logout_and_revocation(client):
    account = await register(client)
    token = client.cookies.get("session")
    me = await client.get("/api/v1/auth/me")
    assert me.json()["id"] == account["id"]
    assert "password" not in me.text
    async with session_factory() as db:
        user = await db.scalar(select(User))
        session = await db.scalar(select(Session))
        assert user.password_hash.startswith("$argon2id$")
        assert token not in session.token_hash
    assert (await write(client, "POST", "/api/v1/auth/logout")).status_code == 204
    client.cookies.set("session", token, domain="test.local", path="/")
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    bad = await client.post(
        "/api/v1/auth/login", json={"email": account["email"], "password": "wrong-password-long"}
    )
    assert bad.status_code == 401
    login = await client.post(
        "/api/v1/auth/login", json={"email": account["email"], "password": "correct-horse-battery"}
    )
    assert login.status_code == 200
    assert any(
        "HttpOnly" in c for c in login.headers.get_list("set-cookie") if c.startswith("session=")
    )
    assert client.cookies.get("session") != token


async def test_expired_session(client):
    await register(client)
    async with session_factory() as db:
        session = await db.scalar(select(Session))
        session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_csrf_origin_and_secret_redaction(client):
    missing_origin = await client.post(
        "/api/v1/auth/register",
        headers={"Origin": "http://evil.test"},
        json={
            "email": "owner@example.com",
            "password": "correct-horse-battery",
            "organization_name": "Builders",
        },
    )
    assert missing_origin.status_code == 403
    await register(client)
    assert (await client.post("/api/v1/projects/", json=PROJECT)).status_code == 403
    assert (
        await client.post(
            "/api/v1/projects/",
            headers={"Origin": "http://evil.test", "X-CSRF-Token": client.cookies.get("csrf")},
            json=PROJECT,
        )
    ).status_code == 403
    short = await client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": "secret"}
    )
    assert short.status_code == 422
    assert "secret" not in short.text
    assert short.json()["request_id"] == short.headers["x-request-id"]


async def test_duplicate_email_case_normalized(client):
    await register(client, "OWNER@example.com")
    duplicate = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "correct-horse-battery",
            "organization_name": "Other",
        },
    )
    assert duplicate.status_code == 409


async def test_crud_pagination_audit(client):
    await register(client)
    project = await create_project(client)
    second = await create_project(client, name="Second")
    listing = (await client.get("/api/v1/projects/?limit=1")).json()
    assert listing["total"] == 2 and listing["items"][0]["id"] == second["id"]
    update = await write(
        client,
        "PUT",
        f"/api/v1/projects/{project['id']}/",
        json={**PROJECT, "name": "Updated", "status": "archived"},
    )
    assert update.status_code == 200 and update.json()["name"] == "Updated"
    assert (await client.get(f"/api/v1/projects/{project['id']}/")).json()["calendar"] == PROJECT[
        "calendar"
    ]
    assert (await write(client, "DELETE", f"/api/v1/projects/{project['id']}/")).status_code == 204
    assert (await client.get(f"/api/v1/projects/{project['id']}/")).status_code == 404
    async with session_factory() as db:
        actions = (await db.scalars(select(AuditEvent.action))).all()
    assert {"project.created", "project.updated", "project.deleted"} <= set(actions)


async def test_cross_organization_isolation(client):
    await register(client)
    project = await create_project(client)
    async with new_client() as stranger:
        await register(stranger, "other@example.com")
        assert (await stranger.get("/api/v1/projects/")).json()["items"] == []
        base = f"/api/v1/projects/{project['id']}"
        assert (await stranger.get(base + "/")).status_code == 404
        assert (await write(stranger, "PUT", base + "/", json=PROJECT)).status_code == 404
        assert (await write(stranger, "DELETE", base + "/")).status_code == 404
        assert (await stranger.get(base + "/members/")).status_code == 404
        assert (await stranger.get(base + "/assets/")).status_code == 404


@pytest.mark.parametrize(
    "role,can_write,can_manage",
    [
        ("viewer", False, False),
        ("reviewer", False, False),
        ("editor", True, False),
        ("manager", True, True),
    ],
)
async def test_project_roles_and_same_org_isolation(client, role, can_write, can_manage):
    await register(client)
    project = await create_project(client)
    unassigned = await create_project(client, name="Hidden")
    member = (
        await write(
            client,
            "POST",
            "/api/v1/auth/members",
            json={"email": "member@example.com", "password": "member-password-long"},
        )
    ).json()
    base = f"/api/v1/projects/{project['id']}"
    assigned = await write(
        client, "PUT", base + "/members/", json={"user_id": member["id"], "role": role}
    )
    assert assigned.status_code == 200
    async with new_client() as other:
        assert (
            await other.post(
                "/api/v1/auth/login",
                json={"email": member["email"], "password": "member-password-long"},
            )
        ).status_code == 200
        assert (await other.get("/api/v1/projects/")).json()["total"] == 1
        assert (await other.get(f"/api/v1/projects/{unassigned['id']}/")).status_code == 404
        assert (await write(other, "POST", "/api/v1/projects/", json=PROJECT)).status_code == 403
        assert (await write(other, "PUT", base + "/", json=PROJECT)).status_code == (
            200 if can_write else 403
        )
        assert (await other.get(base + "/members/")).status_code == (200 if can_manage else 403)
        assert (
            await write(
                other,
                "POST",
                base + "/assets/",
                files={"file": ("note.txt", b"note", "text/plain")},
            )
        ).status_code == (201 if can_write else 403)
    removed = await write(client, "DELETE", base + f"/members/{member['id']}/")
    assert removed.status_code == 204


async def test_cannot_assign_foreign_org_member(client):
    await register(client)
    project = await create_project(client)
    async with new_client() as stranger:
        account = await register(stranger, "other@example.com")
    response = await write(
        client,
        "PUT",
        f"/api/v1/projects/{project['id']}/members/",
        json={"user_id": account["id"], "role": "manager"},
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "changes",
    [
        {"timezone": "Invalid/Nowhere"},
        {"currency": "pkr"},
        {"name": "   "},
        {"calendar": {"working_weekdays": [0, 0], "hours_per_day": 8}},
        {"calendar": {"working_weekdays": [], "hours_per_day": 8}},
        {"calendar": {"working_weekdays": [7], "hours_per_day": 8}},
        {"organization_id": str(uuid4())},
    ],
)
async def test_project_validation(client, changes):
    await register(client)
    assert (
        await write(client, "POST", "/api/v1/projects/", json={**PROJECT, **changes})
    ).status_code == 422


async def test_file_authorization_hash_persistence_and_symlink(client):
    await register(client)
    project = await create_project(client)
    another = await create_project(client, name="Another")
    base = f"/api/v1/projects/{project['id']}/assets/"
    uploaded = await write(
        client, "POST", base, files={"file": ("../../note.txt", b"private note", "text/plain")}
    )
    assert uploaded.status_code == 201
    asset = uploaded.json()
    assert "/" not in asset["filename"]
    assert asset["sha256"] == hashlib.sha256(b"private note").hexdigest()
    download = base + f"{asset['id']}/download"
    assert (await client.get(download)).content == b"private note"
    assert (
        await client.get(f"/api/v1/projects/{another['id']}/assets/{asset['id']}/download")
    ).status_code == 404
    async with new_client() as other:
        assert (await other.get(download)).status_code == 401
        await register(other, "other@example.com")
        assert (await other.get(download)).status_code == 404
    async with session_factory() as db:
        record = await db.scalar(select(Asset))
        path = asset_path(record.object_key)
    assert path.read_bytes() == b"private note"
    path.unlink()
    path.symlink_to("/etc/passwd")
    assert (await client.get(download)).status_code == 404


@pytest.mark.parametrize("replacement", [b"PRIVATE NOTE", b"short", b"private note extra"])
async def test_note_download_rejects_changed_hash_or_size(client, replacement):
    await register(client)
    project = await create_project(client)
    base = f"/api/v1/projects/{project['id']}/assets/"
    uploaded = await write(
        client, "POST", base, files={"file": ("note.txt", b"private note", "text/plain")}
    )
    assert uploaded.status_code == 201
    async with session_factory() as db:
        asset = await db.scalar(select(Asset))
        asset_path(asset.object_key).write_bytes(replacement)
    response = await client.get(base + f"{uploaded.json()['id']}/download")
    assert response.status_code == 409
    assert replacement not in response.content


@pytest.mark.parametrize("replacement", ["directory", "fifo"])
async def test_note_download_rejects_nonregular_files_without_blocking(
    client, monkeypatch, replacement
):
    await register(client)
    project = await create_project(client)
    base = f"/api/v1/projects/{project['id']}/assets/"
    uploaded = await write(
        client, "POST", base, files={"file": ("note.txt", b"private note", "text/plain")}
    )
    assert uploaded.status_code == 201
    async with session_factory() as db:
        asset = await db.scalar(select(Asset))
        path = asset_path(asset.object_key)
    path.unlink()
    if replacement == "fifo":
        os.mkfifo(path)
    else:
        path.mkdir()
    original_open = os.open

    def nonblocking_open(candidate, flags, *args, **kwargs):
        if candidate == path:
            # Fail immediately rather than hang this regression on a FIFO if
            # a future change removes the required nonblocking open flag.
            assert flags & os.O_NONBLOCK
            assert flags & os.O_NOFOLLOW
        return original_open(candidate, flags, *args, **kwargs)

    monkeypatch.setattr("app.models.storage.os.open", nonblocking_open)
    response = await client.get(base + f"{uploaded.json()['id']}/download")
    assert response.status_code == 404


@pytest.mark.parametrize(
    "content,content_type,status",
    [
        (b"", "text/plain", 422),
        (b"\xff", "text/plain", 415),
        (b"a\x00b", "text/plain", 415),
        (b"not ifc", "application/octet-stream", 415),
    ],
)
async def test_reject_invalid_files(client, content, content_type, status):
    await register(client)
    project = await create_project(client)
    response = await write(
        client,
        "POST",
        f"/api/v1/projects/{project['id']}/assets/",
        files={"file": ("input.txt", content, content_type)},
    )
    assert response.status_code == status
    assert list(get_settings().media_root.glob("*")) == []


async def test_file_size_limit(client):
    await register(client)
    project = await create_project(client)
    settings = get_settings()
    previous = settings.max_upload_bytes
    settings.max_upload_bytes = 4
    try:
        response = await write(
            client,
            "POST",
            f"/api/v1/projects/{project['id']}/assets/",
            files={"file": ("note.txt", b"12345", "text/plain")},
        )
        assert response.status_code == 413
        assert list(settings.media_root.glob("*")) == []
    finally:
        settings.max_upload_bytes = previous


async def test_auth_rate_limit(client):
    async with Redis.from_url(get_settings().redis_url) as redis:
        await redis.set("auth-attempts:127.0.0.1", 100, ex=900)
    response = await client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-password-long"}
    )
    assert response.status_code == 429


async def test_request_body_bound(client):
    response = await client.post(
        "/api/v1/auth/login", content=b"x" * (get_settings().max_upload_bytes + 65537)
    )
    assert response.status_code == 413
    assert response.json()["request_id"] == response.headers["x-request-id"]


async def test_health_and_openapi(client):
    assert (await client.get("/health/live")).status_code == 200
    ready = await client.get("/health/ready")
    assert ready.status_code == 200 and all(
        value == "ok" for value in ready.json()["checks"].values()
    )
    schema = (await client.get("/openapi.json")).json()
    assert schema["components"]["securitySchemes"]["APIKeyCookie"]["in"] == "cookie"
    assert "/api/v1/projects/" in schema["paths"]
    subprocess.run(["alembic", "check"], check=True)
