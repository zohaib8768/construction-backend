"""Synthetic translated photos with real saved native IFC references."""

import copy
import io
from uuid import UUID, uuid4

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import func, select

from app.audit.models import AuditEvent
from app.core.db import session_factory
from app.models.storage import asset_path
from app.sitetwin.models import SiteObservation
from tests.conftest import create_project, new_client, write
from tests.test_assistant import login, provision
from tests.test_site_observations import upload as upload_photo
from tests.test_site_registrations import base, import_model, review, save, sources


@pytest.fixture(autouse=True)
def isolated_dispatch(monkeypatch):
    async def no_broker(_):
        return False

    monkeypatch.setattr("app.models.ifc_tasks.dispatch_job", no_broker)


def png(gray):
    output = io.BytesIO()
    Image.fromarray(gray).convert("RGB").save(output, format="PNG")
    return output.getvalue()


async def matching_sources(client, verified=True):
    project, _, model, _, payload = await sources(client)
    source = np.random.default_rng(71).integers(20, 170, (64, 96), dtype=np.uint8)
    target = np.zeros_like(source)
    target[2:, 3:] = source[:-2, :-3] + 20
    photos = []
    for name, pixels in (("reference", source), ("target", target)):
        response = await upload_photo(
            client, project, png(pixels), filename=f"synthetic-{name}.png"
        )
        assert response.status_code == 201, response.text
        photos.append(response.json())
    payload["observation_id"] = photos[0]["id"]
    for point in payload["points"]:
        point["observed_pixel"] = [round(value) for value in point["observed_pixel"]]
    response = await save(client, project, payload)
    assert response.status_code == 201, response.text
    registration = response.json()
    verified_review = None
    if verified:
        response = await review(client, project, registration, decision="verify", confirm=True)
        assert response.status_code == 201, response.text
        verified_review = response.json()
    selected = payload["points"][0]
    body = dict(
        reference_registration_id=registration["id"],
        observation_id=photos[1]["id"],
        model_version_id=model["id"],
        calibration=payload["calibration"],
        points=[{key: value for key, value in selected.items() if key != "observed_pixel"}],
    )
    return project, photos, model, payload, registration, verified_review, body


async def match(client, project, body):
    return await write(client, "POST", base(project) + "/match-pixels/", json=body)


async def test_matches_actual_private_pixels_and_retains_reference_review_without_writes(client):
    project, photos, model, payload, registration, verified, body = await matching_sources(client)
    async with session_factory() as db:
        before = await db.scalar(select(func.count()).select_from(AuditEvent))
    response = await match(client, project, body)
    assert response.status_code == 200, response.text
    result = response.json()
    point = result["points"][0]
    assert point["status"] == "proposed"
    assert point["observed_pixel"] == [
        payload["points"][0]["observed_pixel"][0] + 3,
        payload["points"][0]["observed_pixel"][1] + 2,
    ]
    assert point["correlation"] == pytest.approx(1, abs=1e-12)
    assert result["reference"]["review_hash"] == verified["content_hash"]
    assert result["reference"]["registration_hash"] == registration["content_hash"]
    assert (
        result["reference"]["provenance"]["photo_preview_hash"]
        == photos[0]["photo"]["preview_hash"]
    )
    assert result["provenance"]["photo_preview_hash"] == photos[1]["photo"]["preview_hash"]
    assert result["provenance"]["snapshot_id"] == model["snapshot"]["id"]
    assert result["persisted"] is False and result["review_status"] == "needs_review"
    assert result == (await match(client, project, body)).json()
    assert (await client.get(base(project) + "/")).json()["total"] == 1
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(AuditEvent)) == before


async def test_reference_must_be_currently_verified_and_rejection_invalidates_future_previews(
    client,
):
    project, _, _, _, registration, _, body = await matching_sources(client, verified=False)
    assert (await match(client, project, body)).status_code == 409
    verified = await review(client, project, registration, decision="verify", confirm=True)
    assert verified.status_code == 201
    assert (await match(client, project, body)).status_code == 200
    rejected = await review(
        client, project, registration, decision="reject", expected=verified.json()["id"]
    )
    assert rejected.status_code == 201
    assert (await match(client, project, body)).status_code == 409


async def test_refuses_same_photo_duplicate_pixels_wrong_ifc_and_unlabelled_vertices(client):
    project, photos, _, payload, _, _, body = await matching_sources(client)
    original = copy.deepcopy(body)
    body["observation_id"] = photos[0]["id"]
    assert (await match(client, project, body)).status_code == 422
    async with session_factory() as db:
        photo = await db.get(SiteObservation, UUID(photos[0]["id"]))
        raw = asset_path(str(photo.source_key)).read_bytes()
    duplicate = await upload_photo(client, project, raw, filename="duplicate-reference.png")
    body["observation_id"] = duplicate.json()["id"]
    assert (await match(client, project, body)).status_code == 422
    body = copy.deepcopy(original)
    body["model_version_id"] = (await import_model(client, project))["id"]
    assert (await match(client, project, body)).status_code == 422
    # Save a legitimate reviewed registration with only four of the eight vertices.
    smaller = copy.deepcopy(payload)
    smaller["points"] = smaller["points"][:4]
    reference = (await save(client, project, smaller)).json()
    assert (
        await review(client, project, reference, decision="verify", confirm=True)
    ).status_code == 201
    body = copy.deepcopy(original)
    body["reference_registration_id"] = reference["id"]
    body["points"][0]["vertex_index"] = payload["points"][4]["vertex_index"]
    assert (await match(client, project, body)).status_code == 422


@pytest.mark.parametrize(
    "which,artifact", [(0, "source"), (0, "preview"), (1, "source"), (1, "preview")]
)
async def test_rechecks_both_private_photos_for_tampering(client, which, artifact):
    project, photos, _, _, _, _, body = await matching_sources(client)
    async with session_factory() as db:
        row = await db.get(SiteObservation, UUID(photos[which]["id"]))
        asset_path(str(getattr(row, artifact + "_key"))).write_bytes(b"tampered synthetic evidence")
    assert (await match(client, project, body)).status_code == 409


async def test_matching_rejects_anonymous_csrf_and_unknown_scoped_sources(client):
    project, _, _, _, _, _, body = await matching_sources(client)
    async with new_client() as anonymous:
        assert (await match(anonymous, project, body)).status_code == 401
    assert (await client.post(base(project) + "/match-pixels/", json=body)).status_code == 403
    other = await create_project(client, name="Other synthetic project")
    assert (await match(client, other, body)).status_code == 404
    async with new_client() as outsider:
        from tests.conftest import register

        await register(outsider, email="outside@example.com")
        assert (await match(outsider, project, body)).status_code == 404
    for key in ("reference_registration_id", "observation_id"):
        bad = copy.deepcopy(body)
        bad[key] = str(uuid4())
        assert (await match(client, project, bad)).status_code == 404
    for key in ("world_point_m", "observed_pixel", "correlation"):
        bad = copy.deepcopy(body)
        bad["points"][0][key] = [0, 0, 0]
        assert (await match(client, project, bad)).status_code == 422


@pytest.mark.parametrize(
    "role,allowed", [("viewer", False), ("reviewer", False), ("editor", True), ("manager", True)]
)
async def test_matching_rechecks_write_roles_and_revocation(client, role, allowed):
    project, _, _, _, _, _, body = await matching_sources(client)
    member = await provision(client, project, role)
    async with new_client() as actor:
        await login(actor)
        assert (await match(actor, project, body)).status_code == (200 if allowed else 403)
        assert (
            await write(
                client, "DELETE", f"/api/v1/projects/{project['id']}/members/{member['id']}/"
            )
        ).status_code == 204
        assert (await match(actor, project, body)).status_code == 404


async def test_generated_zoom_roll_views_use_real_private_ifc_api_and_explicit_review(client):
    import json
    import math

    from tests.test_concept import FIXTURE_ROOT

    folder = FIXTURE_ROOT / "site-registrations/textured-column/views"
    bundle = json.loads((folder / "bundle.json").read_text())
    project, _, model, _, _ = await sources(client)
    element = next(e for e in model["snapshot"]["elements"] if e["key"] == bundle["element_key"])
    observations = []
    for view in bundle["views"][:2]:
        response = await upload_photo(
            client,
            project,
            (folder / view["filename"]).read_bytes(),
            filename=view["filename"],
            metadata={
                "observed_at": "2026-10-19T00:00:00Z",
                "location": "Virtual native IFC view; no physical capture",
                "description": "Synthetic AI concrete texture on licensed IFC geometry; generated virtual camera labels only.",
                "is_demo_data": True,
            },
        )
        assert response.status_code == 201, response.text
        observations.append(response.json())
    reference = bundle["views"][0]
    payload = dict(
        observation_id=observations[0]["id"],
        model_version_id=model["id"],
        name="Synthetic native textured column reference",
        calibration=reference["calibration"],
        points=[
            dict(
                label=p["label"],
                element_id=element["id"],
                vertex_index=p["vertex_index"],
                observed_pixel=p["observed_pixel"],
            )
            for p in reference["points"]
        ],
    )
    response = await save(client, project, payload)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert (
        await review(client, project, saved, decision="verify", confirm=True)
    ).status_code == 201
    body = dict(
        reference_registration_id=saved["id"],
        observation_id=observations[1]["id"],
        model_version_id=model["id"],
        calibration=bundle["views"][1]["calibration"],
        points=[{k: v for k, v in p.items() if k != "observed_pixel"} for p in payload["points"]],
    )
    response = await match(client, project, body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["engine_version"] == "sitetwin-patch-match/2.0.0"
    assert result["parameters"]["reference_sampling_scales"] == [0.8, 1, 1.25]
    assert result["reference"]["registration_hash"] == saved["content_hash"]
    assert result["persisted"] is False and result["review_status"] == "needs_review"
    assert result["provenance"]["ifc_source_hash"] == bundle["source_ifc_sha256"]
    assert result["provenance"]["photo_is_demo_data"] is True
    errors = []
    for prediction, truth in zip(result["points"], bundle["views"][1]["points"], strict=True):
        assert prediction["world_point_m"] == pytest.approx(truth["world_point_m"], abs=1e-12)
        assert prediction["projected_pixel"] == pytest.approx(truth["observed_pixel"], abs=1e-9)
        if prediction["status"] == "proposed":
            errors.append(math.dist(prediction["observed_pixel"], truth["observed_pixel"]))
    assert len(errors) == 2 and sum(error > 2 for error in errors) == 1
    assert (await client.get(base(project) + "/")).json()["total"] == 1
