"""Native saved IFC/photo evidence with explicitly invented supplied calibration."""

import asyncio
import copy
import hashlib
import importlib.util
import io
import json
import math
import os
import subprocess
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.core.db import engine, session_factory
from app.models.ifc_models import IfcImportJob
from app.models.models import Asset
from app.models.storage import asset_path
from app.sitetwin import registration_service as service
from app.sitetwin.models import SiteObservation
from app.sitetwin.registration_models import SiteRegistration, SiteRegistrationReview
from app.sitetwin.registration_schemas import SiteRegistrationRead, SiteRegistrationResult
from tests.conftest import create_project, new_client, register, write
from tests.test_assistant import login, provision
from tests.test_concept import FIXTURE_ROOT, concept_input, saved_concept
from tests.test_ifc import INCH_RAW, PRIMARY_RAW, completed
from tests.test_ifc import upload as upload_ifc
from tests.test_site_observations import upload as upload_photo

ANALYTIC = json.loads((FIXTURE_ROOT / "site-registrations" / "analytic-column.json").read_text())


async def test_rendered_licensed_pair_upload_native_references_and_offline_evaluation(client):
    """A matching raster/IFC source pair passes the normal immutable workflow."""
    from pathlib import Path

    folder = FIXTURE_ROOT / "site-registrations" / "rendered-column"
    pair = json.loads((folder / "pair.json").read_text())
    await register(client)
    project = await create_project(client)
    uploaded = await upload_photo(
        client,
        project,
        (folder / "render.png").read_bytes(),
        filename="synthetic-ifc-render.png",
        metadata={
            "observed_at": "2026-10-15T00:00:00Z",
            "location": "Virtual render; no physical site or real capture",
            "description": "Synthetic rendering of the licensed buildingSMART IFC; known virtual camera and generated labels only.",
            "is_demo_data": True,
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    observation = uploaded.json()
    assert observation["photo"]["source_hash"] == pair["image"]["sha256"]
    assert (observation["photo"]["width"], observation["photo"]["height"]) == (512, 384)
    uploaded_model = await upload_ifc(
        client, project, (folder / "source.ifc").read_bytes(), filename="render-pair-source.ifc"
    )
    assert uploaded_model.status_code == 202, uploaded_model.text
    _, model = await completed(client, project, uploaded_model.json())
    element = next(e for e in model["snapshot"]["elements"] if e["key"] == "ifc:71")
    catalogue = await client.get(
        base(project) + "/reference-vertices/",
        params=dict(model_version_id=model["id"], element_id=element["id"], limit=100),
    )
    assert catalogue.status_code == 200
    for point in pair["points"]:
        actual = catalogue.json()["items"][point["vertex_index"]]
        assert actual["world_point_m"] == pytest.approx(point["world_point_m"], abs=1e-12)
    payload = dict(
        name="Synthetic rendered licensed IFC pair",
        observation_id=observation["id"],
        model_version_id=model["id"],
        calibration=pair["calibration"],
        points=[
            {
                "label": p["label"],
                "element_id": element["id"],
                "vertex_index": p["vertex_index"],
                "observed_pixel": p["observed_pixel"],
            }
            for p in pair["points"]
        ],
    )
    async with session_factory() as db:
        audit_before = await db.scalar(select(func.count()).select_from(AuditEvent))
    proposed = await suggest_pixels(client, project, payload)
    assert proposed.status_code == 200, proposed.text
    proposed = proposed.json()
    assert proposed["engine_version"] == "sitetwin-corners/1.0.0"
    assert proposed["calibration"] == pair["calibration"]
    assert proposed["persisted"] is False and proposed["review_status"] == "needs_review"
    assert proposed["parameters"] == dict(
        search_radius_px=12,
        min_response=0.0001,
        min_distance_px=3,
        max_candidates_per_point=8,
    )
    assert proposed["provenance"]["photo_source_hash"] == pair["image"]["sha256"]
    assert proposed["provenance"]["photo_preview_hash"] == observation["photo"]["preview_hash"]
    assert proposed["provenance"]["snapshot_id"] == model["snapshot"]["id"]
    assert proposed["provenance"]["ifc_source_hash"] == pair["source_ifc"]["sha256"]
    assert proposed["limitations"] and any(
        "not identified IFC correspondences" in limitation for limitation in proposed["limitations"]
    )
    labels = {point["label"] for point in pair["points"]}
    assert len(proposed["points"]) == len(pair["points"])
    assert any(point["candidates"] for point in proposed["points"])
    for expected, point in zip(pair["points"], proposed["points"], strict=True):
        assert point["label"] == expected["label"] and point["element_id"] == element["id"]
        assert point["world_point_m"] == pytest.approx(expected["world_point_m"], abs=1e-12)
        assert point["projected_pixel"] == pytest.approx(expected["observed_pixel"], abs=1e-9)
        assert point["status"] == ("candidates" if point["candidates"] else "no_features")
        assert len(point["candidates"]) <= 8 and type(point["truncated"]) is bool
        for index, candidate in enumerate(point["candidates"]):
            assert candidate["response"] >= 0.0001
            assert candidate["distance_px"] == pytest.approx(
                math.dist(candidate["observed_pixel"], point["projected_pixel"]), abs=1e-9
            )
            assert candidate["distance_px"] <= 12
            assert 0 <= candidate["observed_pixel"][0] < 512
            assert 0 <= candidate["observed_pixel"][1] < 384
            assert all(
                math.dist(candidate["observed_pixel"], other["observed_pixel"]) >= 3
                for other in point["candidates"][:index]
            )
            assert set(candidate["shared_with_labels"]) <= labels - {point["label"]}
            actual_owners = sorted(
                other["label"]
                for other in proposed["points"]
                if other["label"] != point["label"]
                and any(
                    choice["observed_pixel"] == candidate["observed_pixel"]
                    for choice in other["candidates"]
                )
            )
            assert candidate["shared_with_labels"] == actual_owners
    assert (await suggest_pixels(client, project, payload)).json() == proposed
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(AuditEvent)) == audit_before
        assert await db.scalar(select(func.count()).select_from(SiteRegistration)) == 0
        assert await db.scalar(select(func.count()).select_from(SiteRegistrationReview)) == 0
        for table in ("estimate_versions", "schedule_runs", "scenario_runs"):
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    response = await save(client, project, payload)
    assert response.status_code == 201, response.text
    registration = response.json()
    assert registration["result"]["projected_count"] == 7
    assert registration["result"]["rmse_px"] < 1e-9
    assert registration["provenance"]["ifc_source_hash"] == pair["source_ifc"]["sha256"]
    assert registration["provenance"]["photo_is_demo_data"] is True
    assert registration["provenance"]["model_is_demo_data"] is True
    assert registration["review_status"] == "needs_review"
    evaluator_path = Path("/checks/evaluate-site-registrations.py")
    if not evaluator_path.is_file():
        evaluator_path = (
            Path(__file__).resolve().parents[1] / "scripts/evaluate-site-registrations.py"
        )
    spec = importlib.util.spec_from_file_location("rendered_pair_evaluator", evaluator_path)
    evaluator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(evaluator)
    report = evaluator.evaluate(
        {
            "schema_version": "site-registration-evaluation/1.0.0",
            "dataset_kind": "synthetic",
            "permission": {
                "evaluation_allowed": True,
                "reference": "buildingSMART IFC and derivative renders: CC BY 4.0; retained attribution",
            },
            "cases": [
                {
                    "case_id": "rendered-column",
                    "project_group": pair["project_group"],
                    "split": pair["split"],
                    "registration": registration,
                    "calibration_labels": pair["calibration_labels"],
                    "evaluation_labels": pair["evaluation_labels"],
                    "label_provenance": pair["label_provenance"],
                    "confirm_evaluation_labels_withheld": True,
                }
            ],
        }
    )
    assert report["splits"]["development"]["point_count"] == 7
    assert report["splits"]["development"]["rmse_px"] < 1e-9
    assert report["splits"]["evaluation"]["point_count"] == 0
    assert report["splits"]["evaluation"]["rmse_px"] is None
    assert report["checks"]["real_world_accuracy_established"] is False
    history = await client.get(base(project) + f"/{registration['id']}/")
    assert history.json() == registration


@pytest.fixture(autouse=True)
def isolated_dispatch(monkeypatch):
    async def no_broker(_):
        return False

    monkeypatch.setattr("app.models.ifc_tasks.dispatch_job", no_broker)


def base(project):
    return f"/api/v1/projects/{project['id']}/site-registrations"


async def import_model(client, project):
    uploaded = await upload_ifc(client, project, INCH_RAW, filename="analytic-inch-column.ifc")
    assert uploaded.status_code == 202, uploaded.text
    _, model = await completed(client, project, uploaded.json())
    return model


async def sources(client):
    await register(client)
    project = await create_project(client)
    photo = await upload_photo(client, project)
    assert photo.status_code == 201, photo.text
    observation = photo.json()
    model = await import_model(client, project)
    element = model["snapshot"]["elements"][0]
    catalogue = await client.get(
        base(project) + "/reference-vertices/",
        params=dict(model_version_id=model["id"], element_id=element["id"], limit=100),
    )
    assert catalogue.status_code == 200, catalogue.text
    vertices = catalogue.json()
    assert vertices["total"] == 8
    points = []
    for index, item in enumerate(vertices["items"]):
        match = next(
            corner
            for corner in ANALYTIC["expected_corners"]
            if item["world_point_m"] == pytest.approx(corner["world_point_m"], abs=1e-9)
        )
        points.append(
            dict(
                label=f"Synthetic reference {index + 1}",
                element_id=element["id"],
                vertex_index=item["vertex_index"],
                observed_pixel=match["observed_pixel"],
            )
        )
    payload = dict(
        name="Invented analytic supplied-camera workflow",
        observation_id=observation["id"],
        model_version_id=model["id"],
        calibration=copy.deepcopy(ANALYTIC["calibration"]),
        points=points,
    )
    return project, observation, model, vertices, payload


async def save(client, project, payload):
    return await write(client, "POST", base(project) + "/", json=payload)


def pose_input(payload):
    return {
        "observation_id": payload["observation_id"],
        "model_version_id": payload["model_version_id"],
        "intrinsics": {
            key: value
            for key, value in payload["calibration"].items()
            if key not in {"rotation_world_to_camera", "translation_world_to_camera_m"}
        },
        "points": copy.deepcopy(payload["points"]),
    }


async def pose(client, project, payload):
    return await write(client, "POST", base(project) + "/estimate-pose/", json=pose_input(payload))


def pixel_input(payload):
    return {
        "observation_id": payload["observation_id"],
        "model_version_id": payload["model_version_id"],
        "calibration": copy.deepcopy(payload["calibration"]),
        "points": [
            {key: point[key] for key in ("label", "element_id", "vertex_index")}
            for point in payload["points"]
        ],
    }


async def suggest_pixels(client, project, payload):
    return await write(
        client, "POST", base(project) + "/suggest-pixels/", json=pixel_input(payload)
    )


async def test_pose_preview_uses_pinned_native_vertices_has_no_writes_and_requires_separate_save(
    client,
):
    project, observation, model, vertices, payload = await sources(client)
    async with session_factory() as db:
        before_audit = await db.scalar(select(func.count()).select_from(AuditEvent))
    response = await pose(client, project, payload)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["persisted"] is False and preview["review_status"] == "needs_review"
    assert preview["fit_point_count"] == 8
    assert preview["result"]["rmse_px"] < 1e-8
    assert preview["provenance"]["viewer_hash"] == vertices["viewer_hash"]
    assert preview["provenance"]["photo_preview_hash"] == observation["photo"]["preview_hash"]
    assert preview["provenance"]["snapshot_id"] == model["snapshot"]["id"]
    assert "all 8 supplied points used for fitting" in preview["calibration"]["provenance"]
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(AuditEvent)) == before_audit
        for table in (
            "site_registrations",
            "site_registration_reviews",
            "estimate_versions",
            "schedule_runs",
            "scenario_runs",
        ):
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    assert (await client.get(base(project) + "/")).json()["total"] == 0
    saved = await save(client, project, payload | {"calibration": preview["calibration"]})
    assert saved.status_code == 201, saved.text
    saved = saved.json()
    assert saved["calibration"] == preview["calibration"]
    assert saved["result"] == preview["result"]
    assert saved["review_status"] == "needs_review" and saved["latest_review_id"] is None
    assert saved["engine_version"] == "sitetwin-registration/1.0.0"
    assert (await client.get(base(project) + f"/{saved['id']}/")).json() == saved


async def test_pose_preview_rejects_extra_world_coordinates_malformed_degenerate_and_unknown_references(
    client,
):
    project, _, _, _, payload = await sources(client)
    original = pose_input(payload)
    variants = []
    for field, value in [
        ("fx_px", True),
        ("cx_px", 96),
        ("provenance", "x" * 1701),
        ("confirm_preview_coordinates", False),
    ]:
        invalid = copy.deepcopy(original)
        invalid["intrinsics"][field] = value
        variants.append(invalid)
    for field, value in [
        ("world_point_m", [1, 2, 3]),
        ("vertex_index", 249999),
        ("observed_pixel", [96, 0]),
    ]:
        invalid = copy.deepcopy(original)
        invalid["points"][0][field] = value
        variants.append(invalid)
    variants.append(original | {"points": original["points"][:5]})
    invalid = copy.deepcopy(original)
    invalid["points"][1]["label"] = invalid["points"][0]["label"]
    variants.append(invalid)
    invalid = copy.deepcopy(original)
    for p in invalid["points"]:
        p["observed_pixel"] = [10, 10]
    variants.append(invalid)
    for invalid in variants:
        response = await write(client, "POST", base(project) + "/estimate-pose/", json=invalid)
        assert response.status_code == 422, response.text
    invalid = copy.deepcopy(original)
    invalid["points"][0]["element_id"] = str(uuid4())
    response = await write(client, "POST", base(project) + "/estimate-pose/", json=invalid)
    assert response.status_code == 404
    assert (await client.get(base(project) + "/")).json()["total"] == 0


async def setup(client):
    project, observation, model, vertices, payload = await sources(client)
    response = await save(client, project, payload)
    assert response.status_code == 201, response.text
    return project, observation, model, vertices, payload, response.json()


async def review(
    client,
    project,
    registration,
    *,
    decision="comment",
    expected=None,
    confirm=False,
    comment="Human review of synthetic analytic evidence, no real-world accuracy claim.",
):
    return await write(
        client,
        "POST",
        base(project) + f"/{registration['id']}/reviews/",
        json=dict(
            decision=decision, comment=comment, expected_review_id=expected, confirm_review=confirm
        ),
    )


async def row_fields(model, identity):
    async with session_factory() as db:
        row = await db.get(model, UUID(identity))
        return {
            column.name: copy.deepcopy(getattr(row, column.name))
            for column in model.__table__.columns
        }


async def test_populated_registration_downgrade_preserves_prior_evidence(client):
    # Never let this destructive schema regression target an application database.
    assert os.environ["DATABASE_URL"].rsplit("/", 1)[-1].endswith("_test")
    assert engine.url.database and engine.url.database.endswith("_test")
    project, observation, model, _, _, registration = await setup(client)
    reviewed = await review(client, project, registration, decision="verify", confirm=True)
    assert reviewed.status_code == 201, reviewed.text
    async with session_factory() as db:
        photo = await db.get(SiteObservation, UUID(observation["id"]))
        job = await db.get(IfcImportJob, UUID(model["import_job_id"]))
        asset = await db.get(Asset, job.asset_id)
        asset_id = str(asset.id)
        private_files = {
            str(photo.source_key): observation["photo"]["source_hash"],
            str(photo.preview_key): observation["photo"]["preview_hash"],
            asset.object_key: model["source_hash"],
            job.viewer_key: model["viewer_hash"],
        }
        assert await db.scalar(select(func.count()).select_from(SiteRegistration)) == 1
        assert await db.scalar(select(func.count()).select_from(SiteRegistrationReview)) == 1

    async def prior_evidence():
        documents = []
        for path in (
            f"/api/v1/projects/{project['id']}/",
            f"/api/v1/projects/{project['id']}/site-observations/{observation['id']}/",
            f"/api/v1/projects/{project['id']}/ifc-models/{model['id']}/",
        ):
            response = await client.get(path)
            assert response.status_code == 200, response.text
            documents.append(response.json())
        rows = [
            await row_fields(SiteObservation, observation["id"]),
            await row_fields(IfcImportJob, model["import_job_id"]),
            await row_fields(Asset, asset_id),
        ]
        async with session_factory() as db:
            events = (
                await db.scalars(
                    select(AuditEvent)
                    .where(AuditEvent.project_id == UUID(project["id"]))
                    .order_by(AuditEvent.created_at, AuditEvent.id)
                )
            ).all()
            audit = [
                {
                    column.name: copy.deepcopy(getattr(event, column.name))
                    for column in AuditEvent.__table__.columns
                }
                for event in events
            ]
        hashes = {
            key: hashlib.sha256(asset_path(key).read_bytes()).hexdigest() for key in private_files
        }
        assert hashes == private_files
        return documents, rows, audit, hashes

    before = await prior_evidence()
    assert {event["action"] for event in before[2]} >= {
        "sitetwin.registration.created",
        "sitetwin.registration.reviewed",
    }

    async def legacy_evidence():
        # Current ORM/API readers require columns from later migrations. Inspect
        # the common stored evidence directly while testing the older schema.
        tables = (
            "projects",
            "site_observations",
            "ifc_import_jobs",
            "assets",
            "model_versions",
            "design_snapshots",
            "audit_events",
        )
        async with session_factory() as db:
            rows = {}
            for table in tables:
                value = "to_jsonb(t)"
                if table == "ifc_import_jobs":
                    value += " - 'parent_version_id' - 'edit_provenance'"
                rows[table] = await db.scalar(
                    text(
                        "SELECT md5(coalesce(jsonb_agg(d ORDER BY d->>'id')::text, '[]')) "
                        f"FROM (SELECT {value} AS d FROM {table} t) evidence"
                    )
                )
        hashes = {
            key: hashlib.sha256(asset_path(key).read_bytes()).hexdigest() for key in private_files
        }
        assert hashes == private_files
        return rows, hashes

    legacy_before = await legacy_evidence()
    await engine.dispose()
    try:
        subprocess.run(["alembic", "downgrade", "c19f0e74a2b1"], check=True)
        async with session_factory() as db:
            for table in ("site_registrations", "site_registration_reviews"):
                assert await db.scalar(text("SELECT to_regclass(:table)"), {"table": table}) is None
            assert (
                await db.scalar(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'ifc_import_jobs' "
                        "AND column_name IN ('parent_version_id', 'edit_provenance')"
                    )
                )
                == 0
            )
        assert await legacy_evidence() == legacy_before
    finally:
        # Close connections opened by the downgraded-source assertions before DDL.
        await engine.dispose()
        subprocess.run(["alembic", "upgrade", "head"], check=True)
    subprocess.run(["alembic", "check"], check=True)
    assert await legacy_evidence() == legacy_before
    assert await prior_evidence() == before
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(SiteRegistration)) == 0
        assert await db.scalar(select(func.count()).select_from(SiteRegistrationReview)) == 0


async def test_native_inch_catalogue_preserves_world_placement_and_source_hashes(client):
    project, observation, model, vertices, payload, registration = await setup(client)
    assert hashlib.sha256(INCH_RAW).hexdigest() == ANALYTIC["ifc_source_hash"]
    # Independently from the authored IFC inch coordinates and placements.
    corners = {
        (round(x * 0.0254, 10), round(y * 0.0254, 10), round(z * 0.0254, 10))
        for x in (428, 436)
        for y in (284, 292)
        for z in (48, 168)
    }
    assert {
        tuple(round(value, 10) for value in vertex["world_point_m"]) for vertex in vertices["items"]
    } == corners
    assert (
        vertices["snapshot_id"] == model["snapshot"]["id"]
        and vertices["snapshot_hash"] == model["snapshot"]["content_hash"]
    )
    assert (
        vertices["ifc_source_hash"] == model["source_hash"]
        and vertices["viewer_hash"] == model["viewer_hash"]
    )
    assert (
        registration["result"]["projected_count"] == 8
        and registration["result"]["unsupported_count"] == 0
    )
    assert registration["result"]["rmse_px"] == pytest.approx(0, abs=1e-9)
    assert registration["result"]["max_residual_px"] == pytest.approx(0, abs=1e-9)
    for measured, projected in zip(
        payload["points"], registration["result"]["points"], strict=True
    ):
        assert projected["projected_pixel"] == pytest.approx(measured["observed_pixel"], abs=1e-9)
        assert (
            projected["status"] == "projected" and projected["element_id"] == measured["element_id"]
        )
        assert projected["world_point_m"] == pytest.approx(
            vertices["items"][measured["vertex_index"]]["world_point_m"]
        )
    provenance = registration["provenance"]
    assert provenance == dict(
        observation_hash=observation["content_hash"],
        photo_source_hash=observation["photo"]["source_hash"],
        photo_preview_hash=observation["photo"]["preview_hash"],
        image_width=96,
        image_height=64,
        snapshot_id=model["snapshot"]["id"],
        snapshot_hash=model["snapshot"]["content_hash"],
        ifc_source_hash=model["source_hash"],
        viewer_hash=model["viewer_hash"],
        photo_is_demo_data=True,
        model_is_demo_data=True,
    )
    assert (
        registration["review_status"] == "needs_review" and registration["latest_review_id"] is None
    )
    assert (await client.get(base(project) + f"/{registration['id']}/")).json() == registration
    page = (
        await client.get(
            base(project) + "/reference-vertices/",
            params=dict(
                model_version_id=model["id"], element_id=vertices["element_id"], offset=2, limit=2
            ),
        )
    ).json()
    assert page["items"] == vertices["items"][2:4] and page["total"] == 8
    shifted = copy.deepcopy(payload)
    for point in shifted["points"]:
        point["observed_pixel"][0] += 3
    changed = await save(client, project, shifted)
    assert changed.status_code == 201, changed.text
    assert changed.json()["result"]["rmse_px"] == pytest.approx(3, abs=1e-9)
    assert changed.json()["ordinal"] == 2 and changed.json()["id"] != registration["id"]
    assert (
        await client.get(f"/api/v1/projects/{project['id']}/ifc-models/{model['id']}/")
    ).json() == model
    assert (
        await client.get(f"/api/v1/projects/{project['id']}/site-observations/{observation['id']}/")
    ).json() == observation
    listing = (await client.get(base(project) + "/", params=dict(offset=1, limit=1))).json()
    assert listing["total"] == 2 and listing["items"] == [registration]


async def test_calibration_and_reference_validation_is_strict_and_atomic(client):
    project, _, model, vertices, payload = await sources(client)
    variants = []
    for field, value in [
        ("fx_px", "40"),
        ("fx_px", True),
        ("fx_px", 0),
        ("fy_px", 100001),
        ("cx_px", 96),
        ("confirm_preview_coordinates", False),
        ("confirm_preview_coordinates", 1),
        ("model", "automatic_pose"),
        ("provenance", " "),
    ]:
        invalid = copy.deepcopy(payload)
        invalid["calibration"][field] = value
        variants.append(invalid)
    for matrix in ([[1, 0, 0], [1, 0, 0], [0, 0, 1]], [[-1, 0, 0], [0, 0, -1], [0, 1, 0]]):
        invalid = copy.deepcopy(payload)
        invalid["calibration"]["rotation_world_to_camera"] = matrix
        variants.append(invalid)
    for index in (-1, True, "0", 249999):
        invalid = copy.deepcopy(payload)
        invalid["points"][0]["vertex_index"] = index
        variants.append(invalid)
    for pointvalue in ([96, 10], [5, -1], [True, 10], ["5", 10]):
        invalid = copy.deepcopy(payload)
        invalid["points"][0]["observed_pixel"] = pointvalue
        variants.append(invalid)
    for kind in ("duplicate_label", "duplicate_vertex", "too_few", "injected_world", "unknown_op"):
        invalid = copy.deepcopy(payload)
        if kind == "duplicate_label":
            invalid["points"][1]["label"] = invalid["points"][0]["label"]
        elif kind == "duplicate_vertex":
            invalid["points"][1]["vertex_index"] = invalid["points"][0]["vertex_index"]
        elif kind == "too_few":
            invalid["points"] = invalid["points"][:3]
        elif kind == "injected_world":
            invalid["points"][0]["world_point_m"] = [0, 0, 1]
        else:
            invalid["detect_progress"] = True
        variants.append(invalid)
    for invalid in variants:
        response = await save(client, project, invalid)
        assert response.status_code == 422, response.text
    for nonfinite in (float("nan"), float("inf")):
        invalid = copy.deepcopy(payload)
        invalid["calibration"]["fx_px"] = nonfinite
        response = await client.post(
            base(project) + "/",
            content=json.dumps(invalid),
            headers={
                "Content-Type": "application/json",
                "X-CSRF-Token": client.cookies.get("csrf", ""),
            },
        )
        assert response.status_code == 422, response.text
    assert (await client.get(base(project) + "/")).json()["total"] == 0
    for route in ("/", "/reference-vertices/"):
        params = dict(limit=101, model_version_id=model["id"], element_id=vertices["element_id"])
        assert (await client.get(base(project) + route, params=params)).status_code == 422
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.registration.created")
            )
            == 0
        )


@pytest.mark.parametrize("unsupported", ["behind_camera", "outside_image"])
async def test_unsupported_projection_is_saved_with_null_aggregates_and_cannot_be_verified(
    client, unsupported
):
    project, _, _, _, payload = await sources(client)
    if unsupported == "behind_camera":
        payload["calibration"]["translation_world_to_camera_m"][2] = -100
    else:
        payload["calibration"]["translation_world_to_camera_m"][0] = 1000
    response = await save(client, project, payload)
    assert response.status_code == 201, response.text
    registration = response.json()
    result = registration["result"]
    assert result["unsupported_count"] == 8 and result["projected_count"] == 0
    assert result["rmse_px"] is None and result["max_residual_px"] is None
    assert {point["status"] for point in result["points"]} == {unsupported}
    assert all(
        (point["projected_pixel"] is None) == (unsupported == "behind_camera")
        for point in result["points"]
    )
    assert (
        await review(client, project, registration, decision="verify", confirm=True)
    ).status_code == 409
    comment = await review(client, project, registration)
    assert comment.status_code == 201
    rejected = await review(
        client, project, registration, decision="reject", expected=comment.json()["id"]
    )
    assert rejected.status_code == 201 and rejected.json()["status_after"] == "rejected"
    clone = await row_fields(SiteRegistrationReview, comment.json()["id"])
    clone.update(
        id=uuid4(),
        ordinal=3,
        previous_review_id=UUID(rejected.json()["id"]),
        previous_review_hash=rejected.json()["content_hash"],
        decision="verify",
        confirm_review=True,
        status_after="verified",
    )
    async with session_factory() as db:
        db.add(SiteRegistrationReview(**clone))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


async def test_manual_review_confirmation_stale_history_and_frozen_evidence(client, monkeypatch):
    project, _, _, _, _, registration = await setup(client)
    assert (await review(client, project, registration, decision="verify")).status_code == 422
    first = await review(client, project, registration, decision="verify", confirm=True)
    assert first.status_code == 201, first.text
    first = first.json()
    assert (
        first["status_after"] == "verified"
        and first["registration_hash"] == registration["content_hash"]
    )
    assert (await review(client, project, registration)).status_code == 409
    second = (await review(client, project, registration, expected=first["id"])).json()
    assert (
        second["status_after"] == "verified"
        and second["previous_review_hash"] == first["content_hash"]
    )
    third = (
        await review(client, project, registration, decision="reject", expected=second["id"])
    ).json()
    assert third["status_after"] == "rejected"
    current = (await client.get(base(project) + f"/{registration['id']}/")).json()
    assert (
        current["content_hash"] == registration["content_hash"]
        and current["latest_review_id"] == third["id"]
        and current["review_status"] == "rejected"
    )
    assert (
        await client.get(base(project) + f"/{registration['id']}/reviews/{first['id']}/")
    ).json() == first
    history = (
        await client.get(
            base(project) + f"/{registration['id']}/reviews/", params=dict(offset=1, limit=1)
        )
    ).json()
    assert history["total"] == 3 and history["items"] == [second]
    monkeypatch.setattr(service, "MAX_REVIEWS", 3)
    assert (await review(client, project, registration, expected=third["id"])).status_code == 429


async def test_concurrent_review_expected_chain_has_one_winner(client):
    project, _, _, _, _, registration = await setup(client)
    settled = await asyncio.gather(
        review(client, project, registration, decision="verify", confirm=True),
        review(client, project, registration, decision="reject"),
        return_exceptions=True,
    )
    assert all(not isinstance(item, BaseException) for item in settled), settled
    assert sorted(item.status_code for item in settled) == [201, 409]


@pytest.mark.parametrize(
    "role,can_create,can_review",
    [
        ("viewer", False, False),
        ("editor", True, False),
        ("reviewer", False, True),
        ("manager", True, True),
    ],
)
async def test_roles_current_access_and_reference_catalogue_scope(
    client, role, can_create, can_review
):
    project, _, model, vertices, payload, registration = await setup(client)
    member = await provision(client, project, role)
    async with new_client() as reader:
        await login(reader)
        assert (await reader.get(base(project) + f"/{registration['id']}/")).status_code == 200
        params = dict(model_version_id=model["id"], element_id=vertices["element_id"])
        assert (
            await reader.get(base(project) + "/reference-vertices/", params=params)
        ).status_code == 200
        assert (await save(reader, project, payload)).status_code == (201 if can_create else 403)
        assert (await pose(reader, project, payload)).status_code == (200 if can_create else 403)
        assert (await suggest_pixels(reader, project, payload)).status_code == (
            200 if can_create else 403
        )
        assert (await review(reader, project, registration)).status_code == (
            201 if can_review else 403
        )
        assert (
            await write(
                client, "DELETE", f"/api/v1/projects/{project['id']}/members/{member['id']}/"
            )
        ).status_code == 204
        for suffix in ("/", f"/{registration['id']}/", f"/{registration['id']}/reviews/"):
            assert (await reader.get(base(project) + suffix)).status_code == 404
        assert (
            await reader.get(base(project) + "/reference-vertices/", params=params)
        ).status_code == 404
        assert (await save(reader, project, payload)).status_code == 404
        assert (await pose(reader, project, payload)).status_code == 404
        assert (await suggest_pixels(reader, project, payload)).status_code == 404


async def test_cross_project_tenant_sources_children_csrf_and_no_automatic_domain_writes(client):
    project, _, model, vertices, payload, registration = await setup(client)
    saved = (await review(client, project, registration)).json()
    other = await create_project(client, name="Other selected scope")
    assert (await save(client, other, payload)).status_code == 404
    assert (await pose(client, other, payload)).status_code == 404
    assert (await suggest_pixels(client, other, payload)).status_code == 404
    other_model = await import_model(client, other)
    invalid = copy.deepcopy(payload)
    invalid["model_version_id"] = other_model["id"]
    assert (await save(client, project, invalid)).status_code == 404
    assert (await pose(client, project, invalid)).status_code == 404
    assert (await suggest_pixels(client, project, invalid)).status_code == 404
    invalid = copy.deepcopy(payload)
    invalid["points"][0]["element_id"] = other_model["snapshot"]["elements"][0]["id"]
    assert (await save(client, project, invalid)).status_code == 404
    assert (await pose(client, project, invalid)).status_code == 404
    assert (await suggest_pixels(client, project, invalid)).status_code == 404
    params = dict(
        model_version_id=model["id"], element_id=other_model["snapshot"]["elements"][0]["id"]
    )
    assert (
        await client.get(base(project) + "/reference-vertices/", params=params)
    ).status_code == 404
    concept = await saved_concept(client, project["id"], concept_input())
    invalid = payload | dict(model_version_id=concept["id"])
    assert (await save(client, project, invalid)).status_code == 404
    assert (await suggest_pixels(client, project, invalid)).status_code == 404
    async with new_client() as foreign:
        await register(foreign, "foreign-registration@example.com")
        for suffix in (
            "/",
            f"/{registration['id']}/",
            f"/{registration['id']}/reviews/",
            f"/{registration['id']}/reviews/{saved['id']}/",
        ):
            assert (await foreign.get(base(project) + suffix)).status_code == 404
        assert (await save(foreign, project, payload)).status_code == 404
        assert (await pose(foreign, project, payload)).status_code == 404
        assert (await suggest_pixels(foreign, project, payload)).status_code == 404
    assert (await client.post(base(project) + "/", json=payload)).status_code == 403
    assert (
        await client.post(base(project) + "/estimate-pose/", json=pose_input(payload))
    ).status_code == 403
    assert (
        await client.post(base(project) + "/suggest-pixels/", json=pixel_input(payload))
    ).status_code == 403
    async with new_client() as anonymous:
        assert (await pose(anonymous, project, payload)).status_code == 401
        assert (await suggest_pixels(anonymous, project, payload)).status_code == 401
    assert (
        await client.post(base(project) + f"/{registration['id']}/reviews/", json={})
    ).status_code == 403
    assert (
        await write(client, "DELETE", base(project) + f"/{registration['id']}/")
    ).status_code == 405
    async with session_factory() as db:
        for table in ("estimate_versions", "schedule_runs", "scenario_runs"):
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


@pytest.mark.parametrize("artifact", ["photo_source", "photo_preview", "ifc_source", "viewer"])
async def test_source_and_viewer_tampering_prevents_publication_and_audit(client, artifact):
    project, observation, model, _, payload = await sources(client)
    async with session_factory() as db:
        photo = await db.get(SiteObservation, UUID(observation["id"]))
        job = await db.get(IfcImportJob, UUID(model["import_job_id"]))
        asset = await db.get(Asset, job.asset_id)
        key = dict(
            photo_source=str(photo.source_key),
            photo_preview=str(photo.preview_key),
            ifc_source=asset.object_key,
            viewer=job.viewer_key,
        )[artifact]
    path = asset_path(key)
    path.write_bytes(b"tampered source evidence")
    response = await save(client, project, payload)
    assert response.status_code == 409, response.text
    assert (await pose(client, project, payload)).status_code == 409
    assert (await suggest_pixels(client, project, payload)).status_code == 409
    assert (await client.get(base(project) + "/")).json()["total"] == 0
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.registration.created")
            )
            == 0
        )


@pytest.mark.parametrize("kind", ["symlink", "fifo", "oversize", "invalid_json", "nonfinite"])
async def test_bounded_viewer_reader_rejects_unsafe_artifacts(kind, tmp_path, monkeypatch):
    path = tmp_path / "viewer"
    if kind == "symlink":
        target = tmp_path / "private"
        target.write_bytes(b"private")
        path.symlink_to(target)
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "oversize":
        path.write_bytes(b"{" * 50)
        monkeypatch.setattr(service, "MAX_VIEWER_BYTES", 10)
    elif kind == "nonfinite":
        path.write_bytes(b'{"x":1e999}')
    else:
        path.write_bytes(b"not json")
    monkeypatch.setattr(service, "asset_path", lambda _: path)
    digest = (
        hashlib.sha256(path.read_bytes()).hexdigest()
        if kind not in ("fifo", "symlink")
        else "0" * 64
    )
    with pytest.raises(HTTPException) as error:
        service.read_viewer("unused", digest)
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "action,revocation,status",
    [
        ("create", "session", 401),
        ("create", "role", 403),
        ("review", "organization", 404),
        ("review", "session", 401),
    ],
)
async def test_current_authority_is_refreshed_under_publication_lock(
    client, monkeypatch, action, revocation, status
):
    project, _, _, _, payload, registration = await setup(client)
    original = service.publication_auth
    waiting, release = asyncio.Event(), asyncio.Event()

    async def barrier(*args):
        waiting.set()
        await release.wait()
        return await original(*args)

    monkeypatch.setattr(service, "publication_auth", barrier)
    pending = asyncio.create_task(
        save(client, project, payload)
        if action == "create"
        else review(client, project, registration)
    )
    try:
        await asyncio.wait_for(waiting.wait(), 5)
        if revocation == "session":
            assert (await write(client, "POST", "/api/v1/auth/logout")).status_code == 204
        else:
            async with session_factory() as db:
                actor = UUID(registration["actor_id"])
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
        settled = await asyncio.gather(pending, return_exceptions=True)
    assert not isinstance(settled[0], BaseException) and settled[0].status_code == status
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(SiteRegistration)) == 1
        assert await db.scalar(select(func.count()).select_from(SiteRegistrationReview)) == 0


async def test_limits_validation_and_fresh_hashed_corrupt_saved_evidence_fail_closed(
    client, monkeypatch
):
    project, _, _, _, payload, registration = await setup(client)
    monkeypatch.setattr(service, "MAX_REGISTRATIONS", 1)
    assert (await save(client, project, payload)).status_code == 429
    fields = await row_fields(SiteRegistration, registration["id"])
    for kind in ("reflection", "depth", "outside", "rmse", "residual", "hash"):
        changed = copy.deepcopy(fields)
        if kind == "reflection":
            changed["calibration"]["rotation_world_to_camera"][0] = [-1, 0, 0]
        elif kind == "depth":
            changed["result"]["points"][0]["camera_point_m"][2] = -1
        elif kind == "outside":
            changed["result"]["points"][0]["projected_pixel"][0] = 100
        elif kind == "rmse":
            changed["result"]["rmse_px"] = 1
        elif kind == "residual":
            changed["result"]["points"][0]["observed_pixel"][0] += 1
        changed["content_hash"] = (
            service.registration_hash(SiteRegistrationRead(**changed))
            if kind != "hash"
            else "0" * 64
        )
        with pytest.raises(HTTPException) as error:
            service.read_registration(SiteRegistration(**changed))
        assert error.value.status_code == 409
    result = copy.deepcopy(registration["result"])
    result["points"][1]["element_id"] = result["points"][0]["element_id"].upper()
    result["points"][1]["vertex_index"] = result["points"][0]["vertex_index"]
    with pytest.raises(ValidationError):
        SiteRegistrationResult.model_validate(result)


async def test_database_scope_identity_provenance_chain_immutability_and_project_cascade(client):
    project, _, _, _, _, registration = await setup(client)
    verified = await review(client, project, registration, decision="verify", confirm=True)
    assert verified.status_code == 201, verified.text
    verified = verified.json()
    fields = await row_fields(SiteRegistration, registration["id"])
    other = await create_project(client, name="Other SQL guarded scope")
    other_model = await import_model(client, other)
    for table, identity in (
        ("site_registrations", registration["id"]),
        ("site_registration_reviews", verified["id"]),
    ):
        async with session_factory() as db:
            for statement in (
                f"UPDATE {table} SET content_hash='tampered' WHERE id=:id",
                f"DELETE FROM {table} WHERE id=:id",
            ):
                with pytest.raises(IntegrityError):
                    await db.execute(text(statement), dict(id=UUID(identity)))
                    await db.commit()
                await db.rollback()
    for attack in (
        "project",
        "foreign_element",
        "uuid_alias",
        "photo_hash",
        "snapshot_hash",
        "viewer_hash",
        "demo",
        "counts",
        "actor",
    ):
        clone = copy.deepcopy(fields)
        clone.update(id=uuid4(), ordinal=2)
        if attack == "project":
            clone["project_id"] = UUID(other["id"])
        elif attack == "foreign_element":
            clone["result"]["points"][0]["element_id"] = other_model["snapshot"]["elements"][0][
                "id"
            ]
        elif attack == "uuid_alias":
            clone["result"]["points"][1]["element_id"] = clone["result"]["points"][0][
                "element_id"
            ].upper()
            clone["result"]["points"][1]["vertex_index"] = clone["result"]["points"][0][
                "vertex_index"
            ]
        elif attack in ("photo_hash", "snapshot_hash", "viewer_hash"):
            clone["provenance"]["photo_source_hash" if attack == "photo_hash" else attack] = (
                "0" * 64
            )
        elif attack == "demo":
            clone["provenance"]["model_is_demo_data"] = False
        elif attack == "counts":
            clone["result"]["unsupported_count"] = 1
        else:
            clone["actor_role"] = "reviewer"
        # Intentionally bypass DTO normalization to prove PostgreSQL independently guards ownership/aliases.
        clone["content_hash"] = "a" * 64
        async with session_factory() as db:
            db.add(SiteRegistration(**clone))
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()
    reviewfields = await row_fields(SiteRegistrationReview, verified["id"])
    for attack in ("project", "chain", "hash", "status", "confirmation"):
        clone = copy.deepcopy(reviewfields)
        clone.update(
            id=uuid4(),
            ordinal=2,
            previous_review_id=UUID(verified["id"]),
            previous_review_hash=verified["content_hash"],
        )
        if attack == "project":
            clone["project_id"] = UUID(other["id"])
        elif attack == "chain":
            clone["previous_review_id"] = None
        elif attack == "hash":
            clone["registration_hash"] = "0" * 64
        elif attack == "status":
            clone["status_after"] = "rejected"
        else:
            clone["confirm_review"] = False
        async with session_factory() as db:
            db.add(SiteRegistrationReview(**clone))
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()
    assert (await write(client, "DELETE", f"/api/v1/projects/{project['id']}/")).status_code == 204
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(SiteRegistration)) == 0
        assert await db.scalar(select(func.count()).select_from(SiteRegistrationReview)) == 0
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.registration.created")
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "sitetwin.registration.reviewed")
            )
            == 1
        )


async def test_pixel_preview_rejects_client_measurements_invalid_calibration_and_unavailable_references(
    client,
):
    project, _, _, _, payload = await sources(client)
    original = pixel_input(payload)
    variants = []
    for field, value in (
        ("observed_pixel", [10, 20]),
        ("world_point_m", [0, 0, 1]),
        ("camera_point_m", [0, 0, 1]),
        ("vertex_index", True),
        ("vertex_index", -1),
        ("vertex_index", "0"),
        ("vertex_index", 249999),
        ("label", "two\nlines"),
    ):
        invalid = copy.deepcopy(original)
        invalid["points"][0][field] = value
        variants.append(invalid)
    for field, value in (
        ("fx_px", True),
        ("fx_px", "40"),
        ("fx_px", 0),
        ("cx_px", 96),
        ("confirm_preview_coordinates", False),
        ("rotation_world_to_camera", [[1, 0, 0], [1, 0, 0], [0, 0, 1]]),
        ("translation_world_to_camera_m", [0, 1]),
    ):
        invalid = copy.deepcopy(original)
        invalid["calibration"][field] = value
        variants.append(invalid)
    for kind in (
        "empty",
        "too_many",
        "duplicate_label",
        "duplicate_vertex",
        "top_world",
        "override_parameters",
    ):
        invalid = copy.deepcopy(original)
        if kind == "empty":
            invalid["points"] = []
        elif kind == "too_many":
            invalid["points"] = [
                dict(original["points"][0], label=f"Point {i}", vertex_index=i) for i in range(25)
            ]
        elif kind == "duplicate_label":
            invalid["points"][1]["label"] = invalid["points"][0]["label"]
        elif kind == "duplicate_vertex":
            invalid["points"][1]["vertex_index"] = invalid["points"][0]["vertex_index"]
        elif kind == "top_world":
            invalid["world_point_m"] = [0, 0, 1]
        else:
            invalid["parameters"] = dict(search_radius_px=100000, max_candidates_per_point=10000)
        variants.append(invalid)
    for invalid in variants:
        response = await write(client, "POST", base(project) + "/suggest-pixels/", json=invalid)
        assert response.status_code == 422, response.text
    for field in ("observation_id", "model_version_id", "element_id"):
        invalid = copy.deepcopy(original)
        target = invalid["points"][0] if field == "element_id" else invalid
        target[field] = str(uuid4())
        response = await write(client, "POST", base(project) + "/suggest-pixels/", json=invalid)
        assert response.status_code == 404, response.text
    # A real saved IFC element without mesh must remain unsupported, never guessed.
    uploaded = await upload_ifc(
        client, project, PRIMARY_RAW, filename="licensed-partial-geometry.ifc"
    )
    assert uploaded.status_code == 202, uploaded.text
    _, partial = await completed(client, project, uploaded.json())
    missing = next(
        element for element in partial["snapshot"]["elements"] if not element["geometry"]["render"]
    )
    invalid = copy.deepcopy(original)
    invalid["model_version_id"] = partial["id"]
    invalid["points"] = [
        dict(label="No supported native mesh", element_id=missing["id"], vertex_index=0)
    ]
    response = await write(client, "POST", base(project) + "/suggest-pixels/", json=invalid)
    assert response.status_code == 422 and "mesh" in response.text.lower()
    assert (await client.get(base(project) + "/")).json()["total"] == 0


async def test_pixel_preview_has_explicit_unsupported_statuses_and_flat_or_transparent_manual_fallback(
    client,
):
    project, observation, _, vertices, payload = await sources(client)
    original = pixel_input(payload)
    original["points"] = original["points"][:1]
    world = vertices["items"][original["points"][0]["vertex_index"]]["world_point_m"]
    for status, camera in (
        ("behind_camera", [0, 0, -1]),
        ("outside_image", [-2, 0, 1]),
        ("border_unsupported", [-47 / 40, -31 / 40, 1]),
    ):
        proposed = copy.deepcopy(original)
        proposed["calibration"]["rotation_world_to_camera"] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        proposed["calibration"]["translation_world_to_camera_m"] = [
            camera[i] - world[i] for i in range(3)
        ]
        response = await write(client, "POST", base(project) + "/suggest-pixels/", json=proposed)
        assert response.status_code == 200, response.text
        result = response.json()
        point = result["points"][0]
        assert result["persisted"] is False and result["review_status"] == "needs_review"
        assert (
            point["status"] == status and point["candidates"] == [] and point["truncated"] is False
        )
        assert (point["projected_pixel"] is None) == (status == "behind_camera")
        if status == "border_unsupported":
            assert point["projected_pixel"] == pytest.approx([1, 1], abs=1e-9)
    for mode, colour, supported in (
        ("RGB", (80, 80, 80), True),
        ("RGBA", (80, 80, 80, 255), True),
        ("RGBA", (80, 80, 80, 90), False),
    ):
        output = io.BytesIO()
        Image.new(mode, (96, 64), colour).save(output, format="PNG")
        uploaded = await upload_photo(
            client, project, output.getvalue(), filename="test-only-flat-photo.png"
        )
        assert uploaded.status_code == 201, uploaded.text
        proposed = copy.deepcopy(original)
        proposed["observation_id"] = uploaded.json()["id"]
        response = await write(client, "POST", base(project) + "/suggest-pixels/", json=proposed)
        assert response.status_code == (200 if supported else 422), response.text
        if supported:
            point = response.json()["points"][0]
            assert point["status"] == "no_features" and point["candidates"] == []
            assert point["projected_pixel"] is not None and point["truncated"] is False
        else:
            assert "manual" in response.text.lower() and "transparent" in response.text.lower()
    assert (await client.get(base(project) + "/")).json()["total"] == 0
    assert (
        await client.get(f"/api/v1/projects/{project['id']}/site-observations/{observation['id']}/")
    ).json() == observation
