"""Real isolated image decoding and immutable, project-scoped human evidence."""

import asyncio
import copy
import hashlib
import io
import json
import os
import struct
import zlib
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from PIL import Image, PngImagePlugin
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.db import session_factory
from app.models.storage import asset_path
from app.sitetwin import service, storage
from app.sitetwin.models import SiteObservation, SiteReview
from app.sitetwin.schemas import ENGINE_VERSION
from tests.conftest import create_project, new_client, register, write
from tests.test_assistant import login, provision
from tests.test_concept import FIXTURE_ROOT

FIXTURE = FIXTURE_ROOT / "site-observations" / "synthetic-grid.png"
META = dict(
    observed_at="2026-10-15T09:30:00+05:00",
    location="Synthetic grid, test bay",
    description="Original synthetic test-only pixels; no construction progress claim.",
    is_demo_data=True,
)


def base(project):
    return f"/api/v1/projects/{project['id']}/site-observations"


async def upload(
    client, project, raw=None, *, metadata=None, filename="synthetic-grid.png", media="image/png"
):
    return await write(
        client,
        "POST",
        base(project) + "/",
        files={"file": (filename, FIXTURE.read_bytes() if raw is None else raw, media)},
        data={"metadata": json.dumps(META if metadata is None else metadata)},
    )


async def setup(client):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project)
    assert response.status_code == 201, response.text
    return project, response.json()


async def review(
    client,
    project,
    observation,
    *,
    expected=None,
    decision="comment",
    confirm=False,
    comment="Human review of explicitly synthetic source evidence.",
):
    return await write(
        client,
        "POST",
        base(project) + f"/{observation['id']}/reviews/",
        json=dict(
            decision=decision, comment=comment, expected_review_id=expected, confirm_review=confirm
        ),
    )


def generated_image(*, jpeg=False, alpha=False, orientation=False, animated=False):
    image = Image.new(
        "RGBA" if alpha else "RGB", (6, 4), (20, 50, 100, 90) if alpha else (20, 50, 100)
    )
    output = io.BytesIO()
    options = {}
    if orientation:
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = "PRIVATE GPS AND EXIF TEST METADATA"
        options["exif"] = exif
    if animated:
        options.update(
            save_all=True,
            append_images=[Image.new("RGB", (6, 4), (100, 20, 5))],
            duration=10,
            loop=0,
        )
    if not jpeg:
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "PRIVATE PNG TEXT TEST METADATA")
        options["pnginfo"] = metadata
    image.save(output, format="JPEG" if jpeg else "PNG", **options)
    return output.getvalue()


def enlarged_header(width, height):
    raw = FIXTURE.read_bytes()
    data = struct.pack(">II", width, height) + raw[24:29]
    return raw[:16] + data + struct.pack(">I", zlib.crc32(b"IHDR" + data) & 0xFFFFFFFF) + raw[33:]


async def assert_empty(project):
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(SiteObservation)
                .where(SiteObservation.project_id == UUID(project["id"]))
            )
            == 0
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.observation.created")
            )
            == 0
        )
    assert not list(get_settings().media_root.glob("*"))


async def test_real_native_png_private_source_and_sanitized_preview_exact_provenance(client):
    project, observation = await setup(client)
    photo = observation["photo"]
    source = await client.get(base(project) + f"/{observation['id']}/photo/source/")
    preview = await client.get(base(project) + f"/{observation['id']}/photo/preview/")
    assert source.status_code == preview.status_code == 200
    assert source.content == FIXTURE.read_bytes()
    assert photo["source_hash"] == hashlib.sha256(source.content).hexdigest()
    assert photo["preview_hash"] == hashlib.sha256(preview.content).hexdigest()
    assert photo["source_hash"] != photo["preview_hash"]
    assert photo["source_size_bytes"] == len(source.content) == 270
    assert photo["preview_size_bytes"] == len(preview.content)
    assert (photo["width"], photo["height"], photo["orientation_applied"]) == (96, 64, False)
    with Image.open(io.BytesIO(preview.content)) as image:
        image.load()
        assert image.info == {} and not image.getexif()
        with Image.open(io.BytesIO(source.content)) as original:
            assert original.info and image.tobytes() == original.tobytes()
    assert observation["observed_at"] == "2026-10-15T04:30:00Z"
    assert (
        observation["review_status"] == "needs_review" and observation["latest_review_id"] is None
    )
    assert observation["is_demo_data"] is True and observation["actor_role"] == "admin"
    assert observation["content_hash"] == service.observation_hash(
        service.read_observation(await observation_row(observation))
    )
    assert "source_key" not in json.dumps(observation) and "preview_key" not in json.dumps(
        observation
    )
    for response, disposition, digest in [
        (source, "attachment", photo["source_hash"]),
        (preview, "inline", photo["preview_hash"]),
    ]:
        assert response.headers["content-disposition"].startswith(disposition)
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-security-policy"] == "default-src 'none'; sandbox"
        assert response.headers["x-content-sha256"] == digest
        assert response.headers["content-length"] == str(len(response.content))
    assert (await client.get(base(project) + f"/{observation['id']}/")).json() == observation
    assert (
        await client.get(f"/api/v1/projects/{project['id']}/assets/{observation['id']}/download")
    ).status_code == 404
    async with session_factory() as db:
        event = await db.scalar(
            select(AuditEvent).where(AuditEvent.action == "sitetwin.observation.created")
        )
        assert event is not None


async def observation_row(observation):
    async with session_factory() as db:
        return await db.get(SiteObservation, UUID(observation["id"]))


@pytest.mark.parametrize(
    "jpeg,alpha,orientation", [(True, False, True), (False, True, False), (True, False, False)]
)
async def test_real_jpeg_orientation_and_png_alpha_preserved_without_metadata(
    client, jpeg, alpha, orientation
):
    await register(client)
    project = await create_project(client)
    raw = generated_image(jpeg=jpeg, alpha=alpha, orientation=orientation)
    response = await upload(
        client,
        project,
        raw,
        filename='unsafe"/\\site-photo.jpg' if jpeg else "transparent.png",
        media="image/jpeg" if jpeg else "image/png",
    )
    assert response.status_code == 201, response.text
    observation = response.json()
    assert observation["photo"]["source_filename"] == (
        "site-photo.jpg" if jpeg else "transparent.png"
    )
    assert observation["photo"]["orientation_applied"] is orientation
    preview = await client.get(base(project) + f"/{observation['id']}/photo/preview/")
    assert preview.status_code == 200
    assert b"PRIVATE" not in preview.content
    with Image.open(io.BytesIO(preview.content)) as image:
        assert image.info == {} and not image.getexif()
        assert image.size == ((4, 6) if orientation else (6, 4))
        assert image.mode == ("RGBA" if alpha else "RGB")
        if alpha:
            assert image.getpixel((0, 0))[3] == 90


@pytest.mark.parametrize(
    "changes",
    [
        dict(observed_at="2026-10-15T09:30:00"),
        dict(observed_at=1700000000),
        dict(observed_at="1700000000"),
        dict(observed_at=True),
        dict(location="a\nb"),
        dict(location="a\tb"),
        dict(location=" "),
        dict(description=""),
        dict(description="x" * 2001),
        dict(is_demo_data="true"),
        dict(unexpected="unsupported"),
        dict(description="bad\x00text"),
    ],
)
async def test_metadata_requires_explicit_strict_manual_fields_without_writes(client, changes):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project, metadata=META | changes)
    assert response.status_code == 422, response.text
    await assert_empty(project)


async def test_demo_classification_is_required_and_false_is_preserved(client):
    await register(client)
    project = await create_project(client)
    assert (
        await upload(
            client, project, metadata={k: v for k, v in META.items() if k != "is_demo_data"}
        )
    ).status_code == 422
    response = await upload(client, project, metadata=META | dict(is_demo_data=False))
    assert response.status_code == 201 and response.json()["is_demo_data"] is False


@pytest.mark.parametrize(
    "kind,status",
    [
        ("empty", 422),
        ("truncated", 422),
        ("corrupt", 422),
        ("svg", 422),
        ("wide", 422),
        ("pixels", 422),
        ("animated", 415),
        ("mismatch", 415),
        ("mime", 415),
        ("oversize", 413),
    ],
)
async def test_untrusted_images_are_rejected_by_actual_child_without_orphans(client, kind, status):
    await register(client)
    project = await create_project(client)
    data, media = FIXTURE.read_bytes(), "image/png"
    if kind == "empty":
        data = b""
    elif kind == "truncated":
        data = data[:70]
    elif kind == "corrupt":
        data = data[:40] + b"CORRUPT" + data[47:]
    elif kind == "svg":
        data = b'<svg xmlns="http://www.w3.org/2000/svg"><image href="http://private.invalid/secret"/></svg>'
    elif kind == "wide":
        data = enlarged_header(4097, 1)
    elif kind == "pixels":
        data = enlarged_header(4000, 4000)
    elif kind == "animated":
        data = generated_image(animated=True)
    elif kind == "mismatch":
        media = "image/jpeg"
    elif kind == "mime":
        media = "text/html"
    elif kind == "oversize":
        data += b"0" * (5 * 1024 * 1024)
    response = await upload(client, project, data, media=media)
    assert response.status_code == status, response.text
    assert "Traceback" not in response.text and "PRIVATE" not in response.text
    await assert_empty(project)


async def test_configured_lower_limit_and_concurrent_admission_and_project_capacity(
    client, monkeypatch
):
    await register(client)
    project = await create_project(client)
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 100)
    assert (await upload(client, project)).status_code == 413
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 10 * 1024 * 1024)
    async with service.photo_admission:
        assert (await upload(client, project)).status_code == 429
    monkeypatch.setattr(service, "MAX_OBSERVATIONS", 0)
    assert (await upload(client, project)).status_code == 429
    await assert_empty(project)


async def test_immutable_manual_observations_paginate_and_comments_keep_latest_decision(client):
    project, observation = await setup(client)
    initialhash = observation["content_hash"]
    assert (await review(client, project, observation, decision="verify")).status_code == 422
    verified = await review(client, project, observation, decision="verify", confirm=True)
    assert verified.status_code == 201, verified.text
    first = verified.json()
    assert first["status_after"] == "verified" and first["observation_hash"] == initialhash
    assert (await review(client, project, observation)).status_code == 409
    second = (await review(client, project, observation, expected=first["id"])).json()
    assert second["status_after"] == "verified"
    assert (
        second["previous_review_id"] == first["id"]
        and second["previous_review_hash"] == first["content_hash"]
    )
    third = (
        await review(client, project, observation, expected=second["id"], decision="reject")
    ).json()
    assert third["status_after"] == "rejected"
    current = (await client.get(base(project) + f"/{observation['id']}/")).json()
    assert (
        current["content_hash"] == initialhash
        and current["review_status"] == "rejected"
        and current["latest_review_id"] == third["id"]
    )
    listing = (
        await client.get(
            base(project) + f"/{observation['id']}/reviews/", params=dict(offset=1, limit=1)
        )
    ).json()
    assert listing["total"] == 3 and listing["items"] == [second]
    assert (
        await client.get(base(project) + f"/{observation['id']}/reviews/{first['id']}/")
    ).json() == first
    another = await upload(client, project)
    assert another.status_code == 201
    page = (await client.get(base(project) + "/", params=dict(offset=1, limit=1))).json()
    assert page["total"] == 2 and page["items"] == [current]
    for suffix in ["/", f"/{observation['id']}/reviews/"]:
        assert (await client.get(base(project) + suffix, params=dict(limit=101))).status_code == 422
        assert (await client.get(base(project) + suffix, params=dict(offset=-1))).status_code == 422


async def test_concurrent_review_stale_claim_has_one_winner(client):
    project, observation = await setup(client)
    settled = await asyncio.gather(
        review(client, project, observation, decision="verify", confirm=True),
        review(client, project, observation, decision="reject"),
        return_exceptions=True,
    )
    assert all(not isinstance(item, BaseException) for item in settled), settled
    assert sorted(item.status_code for item in settled) == [201, 409]
    assert (await client.get(base(project) + f"/{observation['id']}/reviews/")).json()["total"] == 1


@pytest.mark.parametrize(
    "role,can_upload,can_review",
    [
        ("viewer", False, False),
        ("editor", True, False),
        ("reviewer", False, True),
        ("manager", True, True),
    ],
)
async def test_project_roles_current_access_and_private_images(
    client, role, can_upload, can_review
):
    project, observation = await setup(client)
    member = await provision(client, project, role)
    async with new_client() as reader:
        await login(reader)
        assert (
            await reader.get(base(project) + f"/{observation['id']}/photo/preview/")
        ).status_code == 200
        assert (
            await reader.get(base(project) + f"/{observation['id']}/photo/source/")
        ).status_code == 200
        assert (await upload(reader, project)).status_code == (201 if can_upload else 403)
        assert (await review(reader, project, observation)).status_code == (
            201 if can_review else 403
        )
        assert (
            await write(
                client, "DELETE", f"/api/v1/projects/{project['id']}/members/{member['id']}/"
            )
        ).status_code == 204
        for suffix in [
            "/",
            f"/{observation['id']}/",
            f"/{observation['id']}/photo/preview/",
            f"/{observation['id']}/photo/source/",
            f"/{observation['id']}/reviews/",
        ]:
            assert (await reader.get(base(project) + suffix)).status_code == 404
        assert (await upload(reader, project)).status_code == 404
        assert (await review(reader, project, observation)).status_code == 404


async def test_cross_project_tenant_auth_csrf_and_unsupported_writes(client):
    project, observation = await setup(client)
    saved = (await review(client, project, observation)).json()
    other = await create_project(client, name="Other scope")
    for suffix in [
        f"/{observation['id']}/",
        f"/{observation['id']}/photo/preview/",
        f"/{observation['id']}/photo/source/",
        f"/{observation['id']}/reviews/",
        f"/{observation['id']}/reviews/{saved['id']}/",
    ]:
        assert (await client.get(base(other) + suffix)).status_code == 404
    assert (await review(client, other, observation)).status_code == 404
    async with new_client() as foreign:
        await register(foreign, "foreign-photo@example.com")
        for suffix in [
            "/",
            f"/{observation['id']}/",
            f"/{observation['id']}/photo/source/",
            f"/{observation['id']}/photo/preview/",
            f"/{observation['id']}/reviews/{saved['id']}/",
        ]:
            assert (await foreign.get(base(project) + suffix)).status_code == 404
        assert (await upload(foreign, project)).status_code == 404
    async with new_client() as anonymous:
        assert (
            await anonymous.get(base(project) + f"/{observation['id']}/photo/preview/")
        ).status_code == 401
    assert (
        await client.post(
            base(project) + "/",
            files={"file": ("photo.png", FIXTURE.read_bytes(), "image/png")},
            data={"metadata": json.dumps(META)},
        )
    ).status_code == 403
    assert (
        await client.post(base(project) + f"/{observation['id']}/reviews/", json={})
    ).status_code == 403
    assert (
        await write(client, "DELETE", base(project) + f"/{observation['id']}/")
    ).status_code == 405
    assert (
        await write(client, "PUT", base(project) + f"/{observation['id']}/", json=META)
    ).status_code == 405


@pytest.mark.parametrize("kind", ["tamper", "symlink", "fifo"])
async def test_photo_integrity_and_nonregular_file_fail_closed(client, kind, tmp_path):
    project, observation = await setup(client)
    row = await observation_row(observation)
    for key, suffix in [(row.source_key, "source"), (row.preview_key, "preview")]:
        path = asset_path(str(key))
        path.unlink()
        if kind == "tamper":
            path.write_bytes(b"tampered private bytes")
        elif kind == "symlink":
            path.symlink_to(FIXTURE)
        else:
            os.mkfifo(path)
        response = await client.get(base(project) + f"/{observation['id']}/photo/{suffix}/")
        assert response.status_code == (409 if kind == "tamper" else 404)
        assert b"tampered private bytes" not in response.content
        path.unlink()


@pytest.mark.parametrize(
    "revocation,status", [("session", 401), ("role", 403), ("organization", 404)]
)
async def test_publication_rechecks_authority_after_native_validation(
    client, monkeypatch, revocation, status
):
    await register(client)
    project = await create_project(client)
    native = service.decode_isolated
    waiting, release = asyncio.Event(), asyncio.Event()

    async def barrier(*args):
        result = await native(*args)
        waiting.set()
        await release.wait()
        return result

    monkeypatch.setattr(service, "decode_isolated", barrier)
    task = asyncio.create_task(upload(client, project))
    try:
        await asyncio.wait_for(waiting.wait(), 10)
        if revocation == "session":
            assert (await write(client, "POST", "/api/v1/auth/logout")).status_code == 204
        else:
            async with session_factory() as db:
                actor = await db.scalar(text("SELECT user_id FROM memberships LIMIT 1"))
                if revocation == "organization":
                    await db.execute(
                        text("DELETE FROM memberships WHERE user_id=:actor"), dict(actor=actor)
                    )
                else:
                    await db.execute(
                        text("UPDATE memberships SET role='member' WHERE user_id=:actor"),
                        dict(actor=actor),
                    )
                    await db.execute(
                        text("UPDATE project_memberships SET role='viewer' WHERE user_id=:actor"),
                        dict(actor=actor),
                    )
                await db.commit()
    finally:
        release.set()
        settled = await asyncio.gather(task, return_exceptions=True)
    assert not isinstance(settled[0], BaseException), settled[0]
    assert settled[0].status_code == status, settled[0].text
    await assert_empty(project)


async def test_failed_publication_removes_already_published_files_and_has_no_audit(
    client, monkeypatch
):
    await register(client)
    project = await create_project(client)
    original = service.publish_file
    calls = 0

    def fail_second(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise HTTPException(503, "Test-only storage failure")
        return original(*args)

    monkeypatch.setattr(service, "publish_file", fail_second)
    assert (await upload(client, project)).status_code == 503
    await assert_empty(project)


async def test_client_cancellation_during_commit_retains_committed_photo_and_audit(
    client, monkeypatch
):
    await register(client)
    project = await create_project(client)
    committed, release = asyncio.Event(), asyncio.Event()
    original_settle = service.settle_commit

    async def held_commit(db):
        original_commit = db.commit

        async def commit_then_wait():
            await original_commit()
            committed.set()
            await release.wait()

        db.commit = commit_then_wait
        return await original_settle(db)

    monkeypatch.setattr(service, "settle_commit", held_commit)
    pending = asyncio.create_task(upload(client, project))
    try:
        await asyncio.wait_for(committed.wait(), 10)
        pending.cancel()
        # The commit task remains protected until its outcome is consumed.
        await asyncio.sleep(0)
    finally:
        release.set()
        await asyncio.gather(pending, return_exceptions=True)
    async with session_factory() as db:
        row = await db.scalar(
            select(SiteObservation).where(SiteObservation.project_id == UUID(project["id"]))
        )
        assert row is not None
        assert (
            asset_path(str(row.source_key)).exists() and asset_path(str(row.preview_key)).exists()
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.observation.created")
            )
            == 1
        )
    assert (await client.get(base(project) + f"/{row.id}/photo/preview/")).status_code == 200


async def test_commit_settlement_survives_repeated_cancellation_without_cancelling_transaction():
    entered, release = asyncio.Event(), asyncio.Event()

    class Database:
        completed = False

        async def commit(self):
            entered.set()
            await release.wait()
            self.completed = True

    db = Database()
    pending = asyncio.create_task(service.settle_commit(db))
    await entered.wait()
    pending.cancel()
    await asyncio.sleep(0)
    pending.cancel()
    await asyncio.sleep(0)
    release.set()
    assert await pending is True
    assert db.completed is True


async def test_review_strict_inputs_bound_and_atomic_audit(client, monkeypatch):
    project, observation = await setup(client)
    path = base(project) + f"/{observation['id']}/reviews/"
    payload = dict(
        decision="verify",
        comment="Explicit human confirmation",
        expected_review_id=None,
        confirm_review=True,
    )
    for change in [
        dict(confirm_review="true"),
        dict(confirm_review=False),
        dict(comment=" "),
        dict(comment="x" * 2001),
        dict(decision="approve"),
        dict(tool="predict_progress"),
    ]:
        assert (await write(client, "POST", path, json=payload | change)).status_code == 422
    assert (
        await write(
            client,
            "POST",
            path,
            json={k: v for k, v in payload.items() if k != "expected_review_id"},
        )
    ).status_code == 422
    monkeypatch.setattr(service, "MAX_REVIEWS", 1)
    first = (await review(client, project, observation)).json()
    assert (await review(client, project, observation, expected=first["id"])).status_code == 429
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.observation.reviewed")
            )
            == 1
        )


async def test_database_immutability_scope_actor_storage_chain_and_project_cascade(client):
    project, observation = await setup(client)
    saved = (await review(client, project, observation, decision="verify", confirm=True)).json()
    other = await create_project(client, name="Other guarded scope")
    for table, identity in [
        ("site_observations", observation["id"]),
        ("site_observation_reviews", saved["id"]),
    ]:
        async with session_factory() as db:
            for query in [
                f"UPDATE {table} SET content_hash='tampered' WHERE id=:id",
                f"DELETE FROM {table} WHERE id=:id",
            ]:
                with pytest.raises(IntegrityError):
                    await db.execute(text(query), dict(id=UUID(identity)))
                    await db.commit()
                await db.rollback()
    original = await observation_row(observation)
    fields = {
        column.name: copy.deepcopy(getattr(original, column.name))
        for column in SiteObservation.__table__.columns
    }
    for attack in ["actor", "storage", "photo"]:
        clone = copy.deepcopy(fields)
        clone.update(id=uuid4(), ordinal=2, source_key=uuid4(), preview_key=uuid4())
        if attack == "actor":
            clone.update(actor_role="reviewer")
        elif attack == "storage":
            clone.update(source_key=original.preview_key)
        else:
            clone["photo"]["source_hash"] = "invalid"
        async with session_factory() as db:
            db.add(SiteObservation(**clone))
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()
    async with session_factory() as db:
        row = await db.get(SiteReview, UUID(saved["id"]))
        reviewfields = {
            column.name: getattr(row, column.name) for column in SiteReview.__table__.columns
        }
    for attack in ["project", "chain", "observationhash", "status"]:
        clone = reviewfields | dict(
            id=uuid4(),
            ordinal=2,
            previous_review_id=UUID(saved["id"]),
            previous_review_hash=saved["content_hash"],
        )
        if attack == "project":
            clone["project_id"] = UUID(other["id"])
        elif attack == "chain":
            clone["previous_review_id"] = None
        elif attack == "observationhash":
            clone["observation_hash"] = "0" * 64
        else:
            clone["status_after"] = "rejected"
        async with session_factory() as db:
            db.add(SiteReview(**clone))
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()
    retained = [asset_path(str(original.source_key)), asset_path(str(original.preview_key))]
    assert (await write(client, "DELETE", f"/api/v1/projects/{project['id']}/")).status_code == 204
    assert all(path.exists() for path in retained)
    assert (
        await client.get(base(project) + f"/{observation['id']}/photo/source/")
    ).status_code == 404
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(SiteObservation)) == 0
        assert await db.scalar(select(func.count()).select_from(SiteReview)) == 0
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.observation.reviewed")
            )
            == 1
        )


async def test_pinned_hash_and_engine_mismatch_reject_reads(client, monkeypatch):
    project, observation = await setup(client)
    row = await observation_row(observation)
    row.content_hash = "0" * 64
    with pytest.raises(HTTPException) as error:
        service.read_observation(row)
    assert error.value.status_code == 409
    monkeypatch.setattr(service, "ENGINE_VERSION", ENGINE_VERSION + "-unavailable")
    assert (await client.get(base(project) + f"/{observation['id']}/")).status_code == 409


async def test_runner_scrubs_environment_and_kills_timed_out_child(monkeypatch, tmp_path):
    source, preview = tmp_path / "source", tmp_path / "preview.png"
    source.write_bytes(FIXTURE.read_bytes())
    captured = {}

    class HungProcess:
        pid = 123456789
        calls = 0

        async def wait(self):
            self.calls += 1
            if self.calls == 1:
                await asyncio.Event().wait()
            return -9

    async def launch(*args, **kwargs):
        captured.update(args=args, **kwargs)
        return HungProcess()

    killed = []
    monkeypatch.setenv("APP_SECRET_KEY", "DO-NOT-LEAK")
    monkeypatch.setattr(storage.asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(storage, "WALL_SECONDS", 0.01)
    monkeypatch.setattr(storage.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(HTTPException) as error:
        await storage.decode_isolated(
            source, hashlib.sha256(source.read_bytes()).hexdigest(), preview
        )
    assert error.value.status_code == 422 and killed
    assert captured["close_fds"] is True and captured["start_new_session"] is True
    assert "APP_SECRET_KEY" not in captured["env"] and "DATABASE_URL" not in captured["env"]
    assert str(captured["env"]).find("DO-NOT-LEAK") == -1
