"""Authenticated immutable edit revision: genuine sandbox and publication, no AI."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.db import session_factory
from app.models.ifc_models import IfcImportJob
from tests.conftest import new_client, register, write
from tests.test_ifc import INCH_RAW, base, completed, setup


@pytest.fixture(autouse=True)
def isolated_dispatch(monkeypatch):
    async def no_broker(_):
        return False

    monkeypatch.setattr("app.models.ifc_tasks.dispatch_job", no_broker)


def body(model):
    return {
        "element_id": model["snapshot"]["elements"][0]["id"],
        "source_hash": model["source_hash"],
        "translation_m": [1, 0.5, 0],
    }


def endpoint(project, model, action="edit-preview/"):
    return base(project) + f"/ifc-models/{model['id']}/{action}"


async def inputs(client):
    project, job = await setup(client, INCH_RAW)
    _, model = await completed(client, project, job)
    return project, model


async def preview(client, project, model):
    response = await write(client, "POST", endpoint(project, model), json=body(model))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "validated", response.text
    return response.json()


def apply_body(model, report):
    return body(model) | {
        "expected_output_hash": report["output_hash"],
        "expected_proof_hash": report["proof_hash"],
        "confirm_human_review": True,
        "reason": "Test-only reviewed translation, requires professional signoff",
        "idempotency_key": str(uuid4()),
    }


async def test_preview_apply_job_parent_proof_idempotency_and_original_unchanged(client):
    project, model = await inputs(client)
    original = (await client.get(base(project) + f"/ifc-models/{model['id']}/source/")).content
    report = await preview(client, project, model)
    assert report["persisted"] is False and report["review_status"] == "needs_review"
    assert (await client.get(base(project) + "/ifc-jobs/")).json()["total"] == 1
    payload = apply_body(model, report)
    created = await write(client, "POST", endpoint(project, model, "edits/"), json=payload)
    assert created.status_code == 202, created.text
    async with session_factory() as db:
        with pytest.raises(IntegrityError):
            await db.execute(
                text("UPDATE ifc_import_jobs SET edit_provenance='{}' WHERE id=:id"),
                {"id": UUID(created.json()["id"])},
            )
        await db.rollback()
    duplicate = await write(client, "POST", endpoint(project, model, "edits/"), json=payload)
    assert duplicate.status_code == 202 and duplicate.json()["id"] == created.json()["id"]
    changed = await write(
        client,
        "POST",
        endpoint(project, model, "edits/"),
        json=payload | {"reason": "Different reason"},
    )
    assert changed.status_code == 409
    imported, child = await completed(client, project, created.json())
    assert (
        child["parent_version_id"] == model["id"] and child["source_hash"] == report["output_hash"]
    )
    assert child["is_demo_data"] is True
    proof = child["snapshot"]["original_input"]["edit_provenance"]
    assert proof["proof_hash"] == report["proof_hash"] and proof["reason"] == payload["reason"]
    assert (
        (await client.get(base(project) + f"/ifc-models/{model['id']}/source/")).content
        == original
        == INCH_RAW
    )
    async with session_factory() as db:
        assert (
            await db.scalar(
                text("SELECT count(*) FROM audit_events WHERE action='ifc.edit.created'")
            )
            == 1
        )
        for table in (
            "estimate_versions",
            "schedule_runs",
            "scenario_runs",
            "ifc_comparison_reviews",
        ):
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    assert (
        await client.get(base(project) + f"/ifc-jobs/{imported['id']}/source/")
    ).content != original
    # Neither queued nor published edit evidence can be rewritten via SQL.
    async with session_factory() as db:
        with pytest.raises(IntegrityError):
            await db.execute(
                text("UPDATE ifc_import_jobs SET edit_provenance='{}' WHERE id=:id"),
                {"id": UUID(imported["id"])},
            )
        await db.rollback()
    assert (await write(client, "DELETE", base(project) + "/")).status_code == 204


async def test_auth_csrf_tenant_element_hash_and_stale_preview_guards(client):
    project, model = await inputs(client)
    path = endpoint(project, model)
    async with new_client() as outsider:
        assert (await write(outsider, "POST", path, json=body(model))).status_code == 401
        await register(outsider, "outside-edit@example.com")
        assert (await write(outsider, "POST", path, json=body(model))).status_code == 404
    assert (await client.post(path, json=body(model))).status_code == 403
    assert (
        await write(client, "POST", path, json=body(model) | {"source_hash": "0" * 64})
    ).status_code == 409
    assert (
        await write(client, "POST", path, json=body(model) | {"element_id": str(uuid4())})
    ).status_code == 404
    report = await preview(client, project, model)
    payload = apply_body(model, report)
    assert (
        await write(
            client,
            "POST",
            endpoint(project, model, "edits/"),
            json=payload | {"expected_proof_hash": "0" * 64},
        )
    ).status_code == 409
    assert (
        await write(
            client,
            "POST",
            endpoint(project, model, "edits/"),
            json=payload | {"confirm_human_review": False},
        )
    ).status_code == 422
    assert (await client.get(base(project) + "/ifc-jobs/")).json()["total"] == 1


@pytest.mark.parametrize(
    "role,expected", [("viewer", 403), ("reviewer", 403), ("editor", 200), ("manager", 200)]
)
async def test_current_project_roles(client, role, expected):
    from tests.test_assistant import login, provision

    project, model = await inputs(client)
    member = await provision(client, project, role)
    async with new_client() as actor:
        await login(actor)
        response = await write(actor, "POST", endpoint(project, model), json=body(model))
        assert response.status_code == expected, response.text
        assert (
            await write(client, "DELETE", base(project) + f"/members/{member['id']}/")
        ).status_code == 204
        assert (
            await write(actor, "POST", endpoint(project, model), json=body(model))
        ).status_code == 404


async def test_session_revocation_during_native_work_cannot_publish(client, monkeypatch):
    from app.accounts.models import Session
    from app.models import edit_service

    project, model = await inputs(client)
    report = await preview(client, project, model)
    genuine = edit_service.edit_isolated

    # The actual native edit still runs; revoke only when it has completed.
    async def work(function, *args):
        result = genuine(*args)
        async with session_factory() as db:
            await db.execute(text("DELETE FROM sessions"))
            await db.commit()
        return result

    monkeypatch.setattr(edit_service, "run_in_threadpool", work)
    response = await write(
        client, "POST", endpoint(project, model, "edits/"), json=apply_body(model, report)
    )
    assert response.status_code == 401, response.text
    async with session_factory() as db:
        assert len((await db.scalars(select(IfcImportJob))).all()) == 1
        assert len((await db.scalars(select(Session))).all()) == 0


async def test_editor_role_downgrade_during_native_apply_prevents_publication(client, monkeypatch):
    from app.models import edit_service
    from tests.test_assistant import login, provision

    project, model = await inputs(client)
    member = await provision(client, project, "editor")
    genuine = edit_service.edit_isolated
    async with new_client() as actor:
        await login(actor)
        report = await preview(actor, project, model)

        async def work(function, *args):
            result = genuine(*args)
            async with session_factory() as db:
                await db.execute(
                    text(
                        "UPDATE project_memberships SET role='viewer' WHERE user_id=:id AND project_id=:project"
                    ),
                    {"id": UUID(member["id"]), "project": UUID(project["id"])},
                )
                await db.commit()
            return result

        monkeypatch.setattr(edit_service, "run_in_threadpool", work)
        response = await write(
            actor, "POST", endpoint(project, model, "edits/"), json=apply_body(model, report)
        )
        assert response.status_code == 403, response.text
    async with session_factory() as db:
        assert len((await db.scalars(select(IfcImportJob))).all()) == 1


async def test_native_edit_lease_rejects_concurrent_work_without_deleting_other_lease(client):
    from redis.asyncio import Redis

    from app.core.config import get_settings

    project, model = await inputs(client)
    async with Redis.from_url(get_settings().redis_url) as redis:
        await redis.set("ifc-edit:active", "test-other-native-worker", ex=180)
        try:
            response = await write(client, "POST", endpoint(project, model), json=body(model))
            assert response.status_code == 429, response.text
            assert await redis.get("ifc-edit:active") == b"test-other-native-worker"
        finally:
            await redis.delete("ifc-edit:active")


async def test_database_rejects_forged_edit_source_output_element_and_vector(client):
    from copy import deepcopy

    project, model = await inputs(client)
    report = await preview(client, project, model)
    response = await write(
        client, "POST", endpoint(project, model, "edits/"), json=apply_body(model, report)
    )
    assert response.status_code == 202, response.text
    async with session_factory() as db:
        row = await db.get(IfcImportJob, UUID(response.json()["id"]))
        original = {
            column.name: deepcopy(getattr(row, column.name)) for column in row.__table__.columns
        }
        await db.rollback()
        for field, value in [
            ("output_hash", "0" * 64),
            ("source_hash", "0" * 64),
            ("element_id", str(uuid4())),
            ("translation_m", [11, 0, 0]),
        ]:
            fields = deepcopy(original)
            fields["id"], fields["idempotency_key"] = uuid4(), uuid4()
            fields["edit_provenance"][field] = value
            db.add(IfcImportJob(**fields))
            with pytest.raises(IntegrityError):
                await db.flush()
            await db.rollback()
