"""Real licensed IFC interoperability and local asynchronous import regressions."""

import asyncio
import hashlib
import json
import subprocess
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.db import engine, session_factory
from app.design.models import DesignSnapshot, Element
from app.models.ifc_models import IfcImportJob
from app.models.ifc_sandbox import SandboxError, parse_isolated
from app.models.ifc_service import claim_job, publish_job, recover_jobs
from app.models.ifc_tasks import process_job
from app.models.models import Asset, ModelVersion
from app.models.storage import asset_path
from app.quantities.models import Quantity
from tests.conftest import create_project, new_client, register, write
from tests.test_concept import FIXTURE_ROOT, concept_input, saved_concept
from tests.test_estimating import GOLDEN as ESTIMATE_GOLDEN
from tests.test_estimating import RATES
from tests.test_estimating import upload as upload_rates

IFC_ROOT = FIXTURE_ROOT / "ifc"
PRIMARY = IFC_ROOT / "Building-Architecture.ifc"
INCH = IFC_ROOT / "column-straight-rectangle-tessellation.ifc"
PRIMARY_RAW = PRIMARY.read_bytes()
INCH_RAW = INCH.read_bytes()
SLOTS = {
    "net_volume": "m3",
    "gross_volume": "m3",
    "net_area": "m2",
    "gross_area": "m2",
    "length": "m",
    "count": "each",
    "geometry_volume": "m3",
}


@pytest.fixture(autouse=True)
def isolate_test_dispatch(monkeypatch):
    # HTTP remains asynchronous: these tests explicitly drive the genuine task pipeline
    # in the isolated test database. Production Celery is exercised by browser tests.
    async def unavailable_broker(_job_id):
        return False

    monkeypatch.setattr("app.models.ifc_tasks.dispatch_job", unavailable_broker)


def base(project):
    return f"/api/v1/projects/{project['id']}"


def metadata(**changes):
    return (
        dict(
            name="Licensed buildingSMART interoperability model",
            source="buildingSMART Certification-datasets CC-BY-4.0, pinned repository fixture",
            is_demo_data=True,
            idempotency_key=str(uuid4()),
        )
        | changes
    )


async def upload(
    client,
    project,
    raw=PRIMARY_RAW,
    *,
    filename="Building-Architecture.ifc",
    mime="application/x-step",
    meta=None,
):
    return await write(
        client,
        "POST",
        base(project) + "/ifc-uploads/",
        files={"file": (filename, raw, mime)},
        data={"metadata": json.dumps(metadata() if meta is None else meta)},
    )


async def setup(client, raw=PRIMARY_RAW):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project, raw)
    assert response.status_code == 202, response.text
    return project, response.json()


async def read_job(client, project, job):
    response = await client.get(base(project) + f"/ifc-jobs/{job['id']}/")
    assert response.status_code == 200, response.text
    return response.json()


async def completed(client, project, job):
    await process_job(UUID(job["id"]))
    imported = await read_job(client, project, job)
    assert imported["status"] == "completed", imported
    response = await client.get(base(project) + f"/ifc-models/{imported['model_version_id']}/")
    assert response.status_code == 200, response.text
    return imported, response.json()


def changed_step(raw, *, replacements=(), inserted=""):
    """Synthetic mutation of a licensed fixture, used only in tests."""
    for old, new in replacements:
        assert old in raw
        raw = raw.replace(old, new)
    if inserted:
        offset = raw.rfind(b"ENDSEC;")
        assert offset >= 0
        raw = raw[:offset] + inserted.encode() + b"\n" + raw[offset:]
    return raw


def test_licensed_fixtures_match_pinned_attribution():
    attribution = json.loads((IFC_ROOT / "metadata.json").read_text())
    assert attribution["license"] == "CC-BY-4.0" and attribution["modified"] is False
    for entry in attribution["files"]:
        raw = (IFC_ROOT / entry["name"]).read_bytes()
        assert len(raw) == entry["size_bytes"]
        assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
    assert "buildingSMART" in (IFC_ROOT / "LICENSE").read_text()


async def test_upload_idempotency_metadata_integrity_and_opaque_local_source(client):
    await register(client)
    project = await create_project(client)
    meta = metadata()
    first = await upload(client, project, filename="../../unsafe name.ifc", meta=meta)
    assert first.status_code == 202, first.text
    job = first.json()
    assert job["status"] == "queued" and job["attempt"] == 1
    assert job["scan_status"] == "not_scanned" and job["model_version_id"] is None
    assert job["error_code"] is None and job["started_at"] is None
    assert job["source_hash"] == hashlib.sha256(PRIMARY_RAW).hexdigest()
    assert job["size"] == len(PRIMARY_RAW) and "/" not in job["filename"]
    duplicate = await upload(client, project, filename="../../unsafe name.ifc", meta=meta)
    assert duplicate.status_code == 202 and duplicate.json()["id"] == job["id"]
    for raw, changed in [
        (INCH_RAW, meta),
        (PRIMARY_RAW, meta | {"source": "Different stated provenance"}),
    ]:
        assert (
            await upload(client, project, raw, filename="../../unsafe name.ifc", meta=changed)
        ).status_code == 409
    assert (await client.get(base(project) + "/ifc-jobs/")).json()["total"] == 1
    async with session_factory() as db:
        row = await db.get(IfcImportJob, UUID(job["id"]))
        asset = await db.get(Asset, row.asset_id)
        assert asset.scan_status == "not_scanned"
        assert (
            str(UUID(asset.object_key)) == asset.object_key and asset.object_key != job["filename"]
        )
        assert asset_path(asset.object_key).read_bytes() == PRIMARY_RAW
        assert await db.scalar(select(func.count()).select_from(ModelVersion)) == 0
        assert await db.scalar(select(func.count()).select_from(Asset)) == 1
        asset_id = asset.id
    # Source downloads must retain the dedicated IFC integrity/content policy;
    # the older text-note endpoint must not provide an alternate asset route.
    assert (await client.get(base(project) + "/assets/")).json() == []
    assert (await client.get(base(project) + f"/assets/{asset_id}/download")).status_code == 404
    source = await client.get(base(project) + f"/ifc-jobs/{job['id']}/source/")
    assert source.status_code == 200 and source.content == PRIMARY_RAW
    assert (
        source.headers["cache-control"] == "no-store"
        and source.headers["x-content-type-options"] == "nosniff"
    )


@pytest.mark.parametrize(
    "raw,filename,mime,status",
    [
        (b"", "empty.ifc", "application/x-step", 422),
        (b"not an IFC", "bad.ifc", "application/x-step", 415),
        (b"PK\x03\x04zip", "model.ifczip", "application/zip", 415),
        (b"<ifcXML/>", "model.ifcxml", "application/xml", 415),
        (PRIMARY_RAW, "image.png", "application/x-step", 415),
        (PRIMARY_RAW, "model.ifc", "image/png", 415),
        (PRIMARY_RAW.replace(b"'IFC4'", b"'IFC2X3'", 1), "legacy.ifc", "application/x-step", 422),
        (PRIMARY_RAW.replace(b"'IFC4'", b"'IFC4X3'", 1), "newer.ifc", "application/x-step", 422),
        (PRIMARY_RAW + b"\x00", "nul.ifc", "application/x-step", 415),
    ],
    ids=[
        "empty",
        "bad-signature",
        "zip",
        "xml",
        "wrong-extension",
        "wrong-mime",
        "ifc2x3",
        "ifc4x3",
        "binary-nul",
    ],
)
async def test_untrusted_upload_signature_schema_and_type_reject_without_records(
    client, raw, filename, mime, status
):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project, raw, filename=filename, mime=mime)
    assert response.status_code == status, response.text
    assert (await client.get(base(project) + "/ifc-jobs/")).json()["total"] == 0
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(Asset)) == 0
    assert not list(get_settings().media_root.glob("*"))


async def test_upload_explicit_metadata_bounds_csrf_and_no_partial_files(client, monkeypatch):
    await register(client)
    project = await create_project(client)
    for changes in [
        dict(name=""),
        dict(source="bad\x00source"),
        dict(is_demo_data="true"),
        dict(idempotency_key="not-a-uuid"),
        dict(extra="unsupported"),
    ]:
        assert (await upload(client, project, meta=metadata(**changes))).status_code == 422
    assert (
        await client.post(
            base(project) + "/ifc-uploads/",
            files={"file": ("model.ifc", PRIMARY_RAW, "application/x-step")},
            data={"metadata": json.dumps(metadata())},
        )
    ).status_code == 403
    monkeypatch.setattr(get_settings(), "max_upload_bytes", len(INCH_RAW) - 1)
    assert (await upload(client, project, INCH_RAW)).status_code == 413
    assert (await client.get(base(project) + "/ifc-jobs/")).json()["total"] == 0
    assert not list(get_settings().media_root.glob("*"))


def test_real_building_authored_quantities_provenance_and_missing_geometry():
    from app.models.ifc_parser import parse_ifc

    parsed = parse_ifc(PRIMARY)
    assert (
        parsed["schema"] == "IFC4"
        and parsed["source_hash"] == hashlib.sha256(PRIMARY_RAW).hexdigest()
    )
    assert (
        parsed["canonical_unit_system"] == "SI" and parsed["coordinate_system"] == "ifc_world_z_up"
    )
    assert parsed["coverage"]["elements"] == 13 and len(parsed["elements"]) == 13
    assert parsed["coverage"]["rendered"] > 0 and parsed["coverage"]["geometry_unavailable"] > 0
    assert parsed["warnings"] and parsed["exclusions"]
    floor = next(e for e in parsed["elements"] if e["express_id"] == 53)
    wall = next(e for e in parsed["elements"] if e["express_id"] == 158)
    floor_q = {q["kind"]: q for q in floor["quantities"]}
    wall_q = {q["kind"]: q for q in wall["quantities"]}
    # The fixture declares length in mm but volume in m3; no double cube conversion.
    assert Decimal(floor_q["net_volume"]["value"]) == Decimal("6.437500000000378")
    assert Decimal(wall_q["length"]["value"]) == Decimal("1.8")
    assert Decimal(wall_q["net_volume"]["value"]) == Decimal("1.2692649352635803")
    assert floor_q["net_volume"]["inputs"] and "62" in json.dumps(floor_q["net_volume"]["inputs"])
    assert floor_q["gross_volume"]["value"] is None
    for element in parsed["elements"]:
        assert {q["kind"]: q["unit"] for q in element["quantities"]} == SLOTS
        assert element["key"] == f"ifc:{element['express_id']}"
        for quantity in element["quantities"]:
            assert quantity["source_type"] == "ifc" and quantity["method"] and quantity["inputs"]
            assert (quantity["status"] == "available") == (quantity["value"] is not None)
            if quantity["value"] is not None:
                assert Decimal(quantity["value"]).is_finite() and Decimal(quantity["value"]) >= 0
        count = next(q for q in element["quantities"] if q["kind"] == "count")
        assert count["value"] == "1" and count["unit"] == "each"


def test_real_conversion_inch_placement_mesh_units_and_explicit_geometry_volume():
    from app.models.ifc_parser import parse_ifc

    parsed = parse_ifc(INCH)
    assert len(parsed["elements"]) == 1
    element = parsed["elements"][0]
    assert element["express_id"] == 71 and element["element_type"] == "IfcColumn"
    quantities = {q["kind"]: q for q in element["quantities"]}
    assert quantities["net_volume"]["value"] is None and quantities["gross_volume"]["value"] is None
    assert float(quantities["geometry_volume"]["value"]) == pytest.approx(0.12585265152, abs=1e-9)
    assert "mesh" in quantities["geometry_volume"]["method"].lower()
    assert quantities["geometry_volume"]["inputs"]["precision_m3"] == "0.000000001"
    viewer = parsed["viewer"]
    mesh = viewer["meshes"][0]
    ox, oy, oz = viewer["origin_m"]
    points = [
        (mesh["positions"][i] + ox, -mesh["positions"][i + 2] + oy, mesh["positions"][i + 1] + oz)
        for i in range(0, len(mesh["positions"]), 3)
    ]
    # Authored placement (432,288,48) inches and box ±4x±4x120 inches.
    assert [min(p[axis] for p in points) for axis in range(3)] == pytest.approx(
        [10.8712, 7.2136, 1.2192], abs=1e-8
    )
    assert [max(p[axis] for p in points) for axis in range(3)] == pytest.approx(
        [11.0744, 7.4168, 4.2672], abs=1e-8
    )
    assert viewer["coordinate_system"] == "local_x_width_y_up_z_depth"
    assert len(mesh["indices"]) % 3 == 0 and len(mesh["positions"]) % 3 == 0


async def test_genuine_async_pipeline_shared_snapshot_mesh_mapping_and_audit(client):
    project, job = await setup(client)
    assert job["status"] == "queued"
    imported, model = await completed(client, project, job)
    assert imported["started_at"] and imported["finished_at"] and imported["error_code"] is None
    assert model["source_type"] == "ifc" and model["design_status"] == "model_assisted"
    assert model["source_hash"] == job["source_hash"] and model["import_job_id"] == job["id"]
    snapshot = model["snapshot"]
    assert (
        snapshot["coordinate_system"] == "ifc_world_z_up"
        and snapshot["canonical_unit_system"] == "SI"
    )
    assert len(snapshot["elements"]) == 13 and len(snapshot["quantities"]) == 91
    elements = {element["key"]: element for element in snapshot["elements"]}
    for quantity in snapshot["quantities"]:
        assert quantity["element_id"] == elements[quantity["element_key"]]["id"]
    viewer = await client.get(base(project) + f"/ifc-models/{model['id']}/viewer-asset/")
    assert (
        viewer.status_code == 200
        and hashlib.sha256(viewer.content).hexdigest() == model["viewer_hash"]
    )
    assert (
        viewer.headers["cache-control"] == "no-store"
        and viewer.headers["x-content-type-options"] == "nosniff"
    )
    payload = viewer.json()
    assert payload["source_hash"] == model["source_hash"]
    for mesh in payload["meshes"]:
        element = elements[mesh["element_key"]]
        assert mesh["element_id"] == element["id"] and mesh["express_id"] == element["express_id"]
        assert mesh["ifc_guid"] == element["external_guid"]
    source = await client.get(base(project) + f"/ifc-models/{model['id']}/source/")
    assert source.content == PRIMARY_RAW
    assert (await client.get(base(project) + "/ifc-models/")).json()["total"] == 1
    assert (await client.get(base(project) + "/model-versions/")).json()["total"] == 0
    assert (await client.get(base(project) + f"/model-versions/{model['id']}/")).status_code == 422
    revision = await write(
        client,
        "POST",
        base(project) + "/concept-models/",
        json=concept_input() | {"parent_version_id": model["id"]},
    )
    assert revision.status_code == 422 and "unsupported" in revision.text.lower()
    async with session_factory() as db:
        version = await db.get(ModelVersion, UUID(model["id"]))
        stored_snapshot = await db.get(DesignSnapshot, UUID(snapshot["id"]))
        assert (
            version.asset_id
            and stored_snapshot.original_input["source_hash"] == model["source_hash"]
        )
        assert await db.scalar(select(func.count()).select_from(Element)) == 13
        assert await db.scalar(select(func.count()).select_from(Quantity)) == 91
        actions = (await db.scalars(text("SELECT action FROM audit_events"))).all()
        assert {"ifc.uploaded", "ifc.started", "ifc.completed"} <= set(actions)


async def test_duplicate_job_claim_completed_noop_and_current_session_independence(client):
    project, job = await setup(client, INCH_RAW)
    outcomes = await asyncio.gather(
        process_job(UUID(job["id"])), process_job(UUID(job["id"])), return_exceptions=True
    )
    assert all(result is None for result in outcomes), outcomes
    completed_job = await read_job(client, project, job)
    assert completed_job["status"] == "completed"
    await process_job(UUID(job["id"]))
    assert await read_job(client, project, job) == completed_job
    assert (
        await write(client, "POST", base(project) + f"/ifc-jobs/{job['id']}/retry/")
    ).status_code == 409
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(ModelVersion)) == 1
        assert await db.scalar(select(func.count()).select_from(DesignSnapshot)) == 1
        assert (
            await db.scalar(text("SELECT count(*) FROM audit_events WHERE action='ifc.completed'"))
            == 1
        )


async def test_failed_parse_bounded_retries_safe_error_and_authorized_source(client):
    project_line = next(line for line in INCH_RAW.splitlines() if line.startswith(b"#37="))
    broken = changed_step(INCH_RAW, replacements=[(project_line, b"")])
    project, job = await setup(client, broken)
    for attempt in [1, 2, 3]:
        await process_job(UUID(job["id"]))
        failed = await read_job(client, project, job)
        assert failed["status"] == "failed" and failed["attempt"] == attempt
        assert (
            failed["error_code"] and failed["error_message"] and failed["model_version_id"] is None
        )
        assert (
            "/app/data" not in failed["error_message"]
            and "Traceback" not in failed["error_message"]
        )
        assert (
            await client.get(base(project) + f"/ifc-jobs/{job['id']}/source/")
        ).content == broken
        response = await write(client, "POST", base(project) + f"/ifc-jobs/{job['id']}/retry/")
        assert response.status_code == (202 if attempt < 3 else 409)
        if attempt < 3:
            assert (
                response.json()["status"] == "queued" and response.json()["attempt"] == attempt + 1
            )
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(ModelVersion)) == 0
        assert await db.scalar(select(func.count()).select_from(DesignSnapshot)) == 0
        assert await db.scalar(select(func.count()).select_from(Asset)) == 1


async def test_durable_queue_broker_outage_stale_claim_and_explicit_retry(client, monkeypatch):
    import app.models.ifc_service as service

    project, job = await setup(client, INCH_RAW)
    async with session_factory() as db:
        assert UUID(job["id"]) in await recover_jobs(db)

        class StaleClock(datetime):
            @classmethod
            def now(cls, timezone=None):
                return datetime.now(timezone) - timedelta(
                    seconds=get_settings().ifc_job_lease_seconds + 1
                )

        with monkeypatch.context() as clock:
            clock.setattr(service, "datetime", StaleClock)
            claim = await claim_job(db, UUID(job["id"]))
        assert claim is not None
        assert await claim_job(db, UUID(job["id"])) is None
    assert (await read_job(client, project, job))["status"] == "running"
    async with session_factory() as db:
        assert UUID(job["id"]) not in await recover_jobs(db)
    failed = await read_job(client, project, job)
    assert failed["status"] == "failed" and failed["error_code"] == "interrupted"
    assert (
        await write(client, "POST", base(project) + f"/ifc-jobs/{job['id']}/retry/")
    ).status_code == 202
    new_job, _ = await completed(client, project, job)
    assert new_job["attempt"] == 2


def test_sandbox_source_checksum_and_symlink_fail_closed(tmp_path):
    source = tmp_path / "source.ifc"
    source.write_bytes(INCH_RAW)
    with pytest.raises(SandboxError) as mismatch:
        parse_isolated(source, "0" * 64)
    assert mismatch.value.code == "source_integrity"
    link = tmp_path / "link.ifc"
    link.symlink_to(source)
    with pytest.raises(SandboxError) as unsafe:
        parse_isolated(link, hashlib.sha256(INCH_RAW).hexdigest())
    assert unsafe.value.code == "invalid_source"


async def provision(client, project, role="editor"):
    response = await write(
        client,
        "POST",
        "/api/v1/auth/members",
        json=dict(email="ifc-member@example.com", password="member-password-long"),
    )
    assert response.status_code == 201, response.text
    member = response.json()
    assert (
        await write(
            client, "PUT", base(project) + "/members/", json=dict(user_id=member["id"], role=role)
        )
    ).status_code == 200
    return member


async def member_login(client):
    assert (
        await client.post(
            "/api/v1/auth/login",
            json=dict(email="ifc-member@example.com", password="member-password-long"),
        )
    ).status_code == 200


@pytest.mark.parametrize("stage", ["claim", "publish"])
async def test_worker_current_write_permission_at_claim_and_publication(client, stage):
    await register(client)
    project = await create_project(client)
    member = await provision(client, project)
    async with new_client() as editor:
        await member_login(editor)
        uploaded = await upload(editor, project, INCH_RAW)
        assert uploaded.status_code == 202, uploaded.text
        job = uploaded.json()
        if stage == "publish":
            async with session_factory() as db:
                claim = await claim_job(db, UUID(job["id"]))
            assert claim is not None
            project_id, token, key, checksum = claim
            parsed = await asyncio.to_thread(parse_isolated, asset_path(key), checksum)
        assert (
            await write(client, "DELETE", base(project) + f"/members/{member['id']}/")
        ).status_code == 204
        if stage == "claim":
            await process_job(UUID(job["id"]))
        else:
            async with session_factory() as db:
                assert await publish_job(db, project_id, UUID(job["id"]), token, parsed) is False
        failed = await read_job(client, project, job)
        assert failed["status"] == "failed" and failed["error_code"] == "authorization_revoked"
        assert (
            await editor.get(base(project) + f"/ifc-jobs/{job['id']}/source/")
        ).status_code == 404
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(ModelVersion)) == 0
        assert await db.scalar(select(func.count()).select_from(Element)) == 0
        assert await db.scalar(select(func.count()).select_from(Quantity)) == 0
    assert len(list(get_settings().media_root.glob("*"))) == 1
    retry = await write(client, "POST", base(project) + f"/ifc-jobs/{job['id']}/retry/")
    assert retry.status_code == 202
    _, model = await completed(client, project, job)
    assert model["source_hash"] == job["source_hash"]


async def test_worker_uses_membership_not_original_session_lifetime(client):
    await register(client)
    project = await create_project(client)
    await provision(client, project)
    async with new_client() as editor:
        await member_login(editor)
        response = await upload(editor, project, INCH_RAW)
        assert response.status_code == 202
        job = response.json()
        assert (await write(editor, "POST", "/api/v1/auth/logout")).status_code == 204
        assert (await editor.get(base(project) + f"/ifc-jobs/{job['id']}/")).status_code == 401
    await completed(client, project, job)


@pytest.mark.parametrize(
    "role,can_write", [("viewer", False), ("reviewer", False), ("editor", True), ("manager", True)]
)
async def test_ifc_all_routes_roles_foreign_unassigned_and_revoked_downloads(
    client, role, can_write
):
    project, job = await setup(client, INCH_RAW)
    _, model = await completed(client, project, job)
    hidden = await create_project(client)
    member = await provision(client, project, role)
    routes = [
        "/ifc-jobs/",
        f"/ifc-jobs/{job['id']}/",
        f"/ifc-jobs/{job['id']}/source/",
        "/ifc-models/",
        f"/ifc-models/{model['id']}/",
        f"/ifc-models/{model['id']}/source/",
        f"/ifc-models/{model['id']}/viewer-asset/",
    ]
    async with new_client() as other:
        await member_login(other)
        for route in routes:
            assert (await other.get(base(project) + route)).status_code == 200
            assert (await other.get(base(hidden) + route)).status_code == 404
        assert (await upload(other, project, INCH_RAW)).status_code == (202 if can_write else 403)
        assert (
            await write(other, "POST", base(project) + f"/ifc-jobs/{job['id']}/retry/")
        ).status_code == (409 if can_write else 403)
        assert (
            await write(client, "DELETE", base(project) + f"/members/{member['id']}/")
        ).status_code == 204
        for route in routes:
            assert (await other.get(base(project) + route)).status_code == 404
    async with new_client() as stranger:
        for route in routes:
            assert (await stranger.get(base(project) + route)).status_code == 401
        await register(stranger, "ifc-stranger@example.com")
        for route in routes:
            assert (await stranger.get(base(project) + route)).status_code == 404
        assert (await upload(stranger, project, INCH_RAW)).status_code == 404
    for route in routes[1:3] + routes[4:]:
        assert (await client.get(base(hidden) + route)).status_code == 404
    for route in ["/ifc-jobs/", "/ifc-models/"]:
        page = (await client.get(base(project) + route + "?limit=1&offset=0")).json()
        assert len(page["items"]) == 1 and page["total"] >= 1
        assert (await client.get(base(project) + route + "?limit=101")).status_code == 422


async def test_sources_viewer_tamper_symlink_and_missing_file_are_not_served(client, tmp_path):
    project, job = await setup(client, INCH_RAW)
    _, model = await completed(client, project, job)
    async with session_factory() as db:
        imported = await db.get(IfcImportJob, UUID(job["id"]))
        source = await db.get(Asset, imported.asset_id)
        keys = [
            (source.object_key, f"/ifc-jobs/{job['id']}/source/", INCH_RAW),
            (
                imported.viewer_key,
                f"/ifc-models/{model['id']}/viewer-asset/",
                asset_path(imported.viewer_key).read_bytes(),
            ),
        ]
    for key, route, raw in keys:
        path = asset_path(key)
        path.write_bytes(b"tampered")
        assert (await client.get(base(project) + route)).status_code == 409
        path.unlink()
        secret = tmp_path / "outside-secret.txt"
        secret.write_text("private unrelated data")
        path.symlink_to(secret)
        response = await client.get(base(project) + route)
        assert response.status_code == 404 and "private unrelated data" not in response.text
        path.unlink()
        assert (await client.get(base(project) + route)).status_code == 404
        path.write_bytes(raw)


async def test_shared_ifc_versions_immutable_no_late_children_scope_and_project_cascade(client):
    project, job = await setup(client, INCH_RAW)
    _, model = await completed(client, project, job)
    other = await create_project(client)
    async with session_factory() as db:
        for table in [ModelVersion, DesignSnapshot, Element, Quantity, IfcImportJob, Asset]:
            row = await db.scalar(select(table).limit(1))
            for operation in ["UPDATE", "DELETE"]:
                sql = (
                    f"UPDATE {table.__tablename__} SET id=id WHERE id=:id"
                    if operation == "UPDATE"
                    else f"DELETE FROM {table.__tablename__} WHERE id=:id"
                )
                with pytest.raises(IntegrityError):
                    await db.execute(text(sql), {"id": row.id})
                await db.rollback()
                row = await db.scalar(select(table).limit(1))
        quantity = await db.scalar(select(Quantity))
        clone = {
            c.name: getattr(quantity, c.name)
            for c in Quantity.__table__.columns
            if c.name not in {"id", "created_at"}
        }
        clone["kind"] = "late-forbidden"
        db.add(Quantity(id=uuid4(), **clone))
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()
        original = await db.get(ModelVersion, UUID(model["id"]))
        values = {
            c.name: getattr(original, c.name)
            for c in ModelVersion.__table__.columns
            if c.name not in {"id", "created_at", "created_txid"}
        }
        values["project_id"] = UUID(other["id"])
        db.add(ModelVersion(id=uuid4(), **values))
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()
    retained_files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in get_settings().media_root.glob("*")
    }
    assert len(retained_files) == 2
    assert (await write(client, "DELETE", base(project) + "/")).status_code == 204
    async with session_factory() as db:
        for table in [ModelVersion, DesignSnapshot, Element, Quantity, IfcImportJob, Asset]:
            assert await db.scalar(select(func.count()).select_from(table)) == 0
        assert (
            await db.scalar(text("SELECT count(*) FROM audit_events WHERE action='ifc.completed'"))
            == 1
        )
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in get_settings().media_root.glob("*")
    } == retained_files
    for suffix in [
        f"/ifc-jobs/{job['id']}/source/",
        f"/ifc-models/{model['id']}/source/",
        f"/ifc-models/{model['id']}/viewer-asset/",
    ]:
        assert (await client.get(base(project) + suffix)).status_code == 404


async def test_same_bytes_reimports_have_stable_semantic_snapshot_hash(client):
    project, job = await setup(client, INCH_RAW)
    _, first = await completed(client, project, job)
    response = await upload(client, project, INCH_RAW)
    assert response.status_code == 202
    _, second = await completed(client, project, response.json())
    assert first["id"] != second["id"] and first["snapshot"]["id"] != second["snapshot"]["id"]
    assert first["snapshot"]["content_hash"] == second["snapshot"]["content_hash"]
    assert first["viewer_hash"] != second["viewer_hash"]


def test_synthetic_duplicate_guids_missing_geometry_and_ambiguous_authored_quantities(tmp_path):
    from app.models.ifc_parser import parse_ifc

    raw = changed_step(
        PRIMARY_RAW,
        replacements=[
            (b"'3wdauVJT5Fx9drrREiDqA$'", b"'1AQAupaRP1txwK1AGiN61V'"),
            (b"'slab on grade',#68,#80", b"'slab on grade',#68,$"),
            (b"(#62,#63,#64)", b"(#62,#63,#64,#999999)"),
        ],
        inserted="#999999=IFCQUANTITYVOLUME('NetVolume',$,$,100.,$);",
    )
    path = tmp_path / "synthetic-mutated-building.ifc"
    path.write_bytes(raw)
    parsed = parse_ifc(path)
    duplicates = [e for e in parsed["elements"] if e["express_id"] in {158, 182}]
    assert all(e["external_guid"] is None for e in duplicates)
    assert all(e["inputs"]["original_guid"] == "1AQAupaRP1txwK1AGiN61V" for e in duplicates)
    assert any("duplicate" in warning.lower() for warning in parsed["warnings"])
    floor = next(e for e in parsed["elements"] if e["express_id"] == 53)
    assert floor["geometry"]["render"] is False
    q = next(q for q in floor["quantities"] if q["kind"] == "net_volume")
    assert q["value"] is None and any("ambiguous" in warning.lower() for warning in q["warnings"])
    assert next(q for q in floor["quantities"] if q["kind"] == "net_area")["value"] is not None


@pytest.mark.parametrize("units", [b"(#16,#17)", b"(#15,#16,#17,#19)"])
def test_missing_or_ambiguous_length_units_never_guess_geometry_or_length(tmp_path, units):
    from app.models.ifc_parser import parse_ifc

    path = tmp_path / "synthetic-units.ifc"
    path.write_bytes(changed_step(PRIMARY_RAW, replacements=[(b"(#15,#16,#17)", units)]))
    parsed = parse_ifc(path)
    assert not parsed["viewer"]["meshes"]
    wall = next(e for e in parsed["elements"] if e["express_id"] == 158)
    qs = {q["kind"]: q for q in wall["quantities"]}
    assert qs["length"]["value"] is None and qs["geometry_volume"]["value"] is None
    assert Decimal(qs["net_volume"]["value"]) == Decimal("1.2692649352635803")


def test_physical_element_limit_is_explicit_not_silently_truncated(tmp_path):
    from app.models.ifc_parser import IfcParseError, parse_ifc

    clones = "\n".join(
        f"#{900000 + i}=IFCCOLUMN('{i:022d}',$,'Synthetic column {i}',$,$,#121,#111,$,.COLUMN.);"
        for i in range(201)
    )
    path = tmp_path / "synthetic-over-limit.ifc"
    path.write_bytes(changed_step(INCH_RAW, inserted=clones))
    with pytest.raises(IfcParseError) as limited:
        parse_ifc(path)
    assert limited.value.code == "resource_limit"


async def test_populated_downgrade_removes_ifc_models_and_estimates_retains_concepts_rates_audit(
    client,
):
    project, job = await setup(client, INCH_RAW)
    _, model = await completed(client, project, job)
    concept = await saved_concept(client, project["id"])
    library_response = await upload_rates(client, project)
    assert library_response.status_code == 201
    library = library_response.json()
    mappings = [
        dict(
            quantity_id=q["id"],
            disposition="rate" if q["kind"] == "geometry_volume" else "exclude",
            rate_item_id=next(r["id"] for r in library["items"] if r["unit"] == "m3")
            if q["kind"] == "geometry_volume"
            else None,
            reason="Explicit synthetic rollback scope",
        )
        for q in model["snapshot"]["quantities"]
    ]
    estimate = await write(
        client,
        "POST",
        base(project) + "/estimates/",
        json=dict(
            name="Synthetic IFC rollback BOQ",
            model_version_id=model["id"],
            rate_library_id=library["id"],
            mappings=mappings,
            additions=ESTIMATE_GOLDEN["additions"],
        ),
    )
    assert estimate.status_code == 201, estimate.text
    await engine.dispose()
    try:
        subprocess.run(["alembic", "downgrade", "94d875ec2c14"], check=True)
        async with session_factory() as db:
            assert (
                await db.scalar(text("SELECT count(*) FROM model_versions WHERE source_type='ifc'"))
                == 0
            )
            assert await db.scalar(text("SELECT count(*) FROM estimate_versions")) == 0
            assert await db.scalar(text("SELECT count(*) FROM estimate_lines")) == 0
            assert (
                await db.scalar(
                    text("SELECT count(*) FROM model_versions WHERE id=:id"),
                    {"id": UUID(concept["id"])},
                )
                == 1
            )
            assert await db.scalar(text("SELECT count(*) FROM rate_libraries")) == 1
            assert (
                await db.scalar(
                    text("SELECT count(*) FROM audit_events WHERE action='ifc.completed'")
                )
                == 1
            )
    finally:
        subprocess.run(["alembic", "upgrade", "head"], check=True)
        await engine.dispose()
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(IfcImportJob)) == 0


def test_external_ifc_references_are_not_fetched_in_isolated_import(tmp_path):
    private = tmp_path / "private-not-an-ifc-reference.txt"
    private.write_text("IFC parser must not read this unrelated private content")
    raw = changed_step(
        INCH_RAW,
        inserted=f"#999999=IFCDOCUMENTREFERENCE('{private.as_uri()}',$,'External metadata only',$,$);\n#999998=IFCDOCUMENTREFERENCE('http://127.0.0.1:9/private',$,'Network metadata only',$,$);",
    )
    source = tmp_path / "synthetic-external-references.ifc"
    source.write_bytes(raw)
    parsed = parse_isolated(source, hashlib.sha256(raw).hexdigest())
    assert parsed["source_hash"] == hashlib.sha256(raw).hexdigest()
    assert len(parsed["elements"]) == 1
    assert "IFC parser must not read" not in json.dumps(parsed)
    assert any("external resource" in value.lower() for value in parsed["exclusions"])


@pytest.mark.parametrize("model_is_demo", [True, False])
async def test_ifc_estimate_demo_classification_distinguishes_model_from_rates(
    client, model_is_demo
):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project, INCH_RAW, meta=metadata(is_demo_data=model_is_demo))
    assert response.status_code == 202, response.text
    _, model = await completed(client, project, response.json())
    # This test explicitly changes fixture classification flags; values remain invented
    # test rates, never published or seeded as real market data.
    rates_response = await upload_rates(client, project, RATES.replace(b"true", b"false"))
    assert rates_response.status_code == 201, rates_response.text
    library = rates_response.json()
    assert library["is_demo_data"] is False and all(
        r["is_demo_data"] is False for r in library["items"]
    )
    rate_id = next(r["id"] for r in library["items"] if r["unit"] == "m3")
    mappings = [
        dict(
            quantity_id=q["id"],
            disposition="rate" if q["kind"] == "geometry_volume" else "exclude",
            rate_item_id=rate_id if q["kind"] == "geometry_volume" else None,
            reason="Explicit synthetic classification regression scope",
        )
        for q in model["snapshot"]["quantities"]
    ]
    estimate_response = await write(
        client,
        "POST",
        base(project) + "/estimates/",
        json=dict(
            name="Synthetic IFC classification regression",
            model_version_id=model["id"],
            rate_library_id=library["id"],
            mappings=mappings,
            additions=ESTIMATE_GOLDEN["additions"],
        ),
    )
    assert estimate_response.status_code == 201, estimate_response.text
    estimate = estimate_response.json()
    assert estimate["is_demo_data"] is model_is_demo
    assert (
        any("demonstration ifc source" in warning.lower() for warning in estimate["warnings"])
        is model_is_demo
    )
    assert not any("demonstration rates" in warning.lower() for warning in estimate["warnings"])
    saved = await client.get(base(project) + f"/estimates/{estimate['id']}/")
    assert saved.status_code == 200 and saved.json() == estimate


async def test_project_active_import_capacity_atomic_replay_and_retry(client):
    project, complete_job = await setup(client, INCH_RAW)
    await completed(client, project, complete_job)
    project_line = next(line for line in INCH_RAW.splitlines() if line.startswith(b"#37="))
    broken = changed_step(INCH_RAW, replacements=[(project_line, b"")])
    failed_upload = await upload(client, project, broken)
    assert failed_upload.status_code == 202
    failed_job = failed_upload.json()
    await process_job(UUID(failed_job["id"]))
    assert (await read_job(client, project, failed_job))["status"] == "failed"
    # Completed and failed jobs do not consume active capacity. Race 21 new
    # requests against the real project-row lock; exactly 20 may persist.
    inputs = [metadata(name=f"Synthetic capacity regression {index}") for index in range(21)]
    responses = await asyncio.gather(
        *(upload(client, project, INCH_RAW, meta=meta) for meta in inputs), return_exceptions=True
    )
    assert all(not isinstance(response, BaseException) for response in responses), responses
    assert sum(response.status_code == 202 for response in responses) == 20
    assert sum(response.status_code == 429 for response in responses) == 1
    accepted = [
        (response.json(), meta)
        for response, meta in zip(responses, inputs, strict=True)
        if response.status_code == 202
    ]
    rejected = next(response for response in responses if response.status_code == 429)
    assert "capacity" in rejected.text.lower()
    assert (await client.get(base(project) + "/ifc-jobs/")).json()["total"] == 22
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(Asset)
                .where(Asset.project_id == UUID(project["id"]))
            )
            == 22
        )
        assert await claim_job(db, UUID(accepted[0][0]["id"])) is not None
    saved_files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in get_settings().media_root.glob("*")
    }
    assert len(saved_files) == 23  # 22 sources and one completed viewer.
    replay = await upload(client, project, INCH_RAW, meta=accepted[0][1])
    assert replay.status_code == 202 and replay.json()["id"] == accepted[0][0]["id"]
    assert replay.json()["status"] == "running"
    assert (await upload(client, project, INCH_RAW)).status_code == 429
    retry = await write(client, "POST", base(project) + f"/ifc-jobs/{failed_job['id']}/retry/")
    assert retry.status_code == 429
    unchanged = await read_job(client, project, failed_job)
    assert unchanged["status"] == "failed" and unchanged["attempt"] == 1
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in get_settings().media_root.glob("*")
    } == saved_files
    # Completing one queued job opens a slot for an explicit retry of the
    # retained failed source, without creating another source asset.
    await completed(client, project, accepted[1][0])
    retry = await write(client, "POST", base(project) + f"/ifc-jobs/{failed_job['id']}/retry/")
    assert retry.status_code == 202 and retry.json()["attempt"] == 2
    assert retry.json()["source_hash"] == failed_job["source_hash"]
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(Asset)
                .where(Asset.project_id == UUID(project["id"]))
            )
            == 22
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(IfcImportJob)
                .where(
                    IfcImportJob.project_id == UUID(project["id"]),
                    IfcImportJob.status.in_(("queued", "running")),
                )
            )
            == 20
        )
    other = await create_project(client)
    assert (await upload(client, other, INCH_RAW)).status_code == 202
