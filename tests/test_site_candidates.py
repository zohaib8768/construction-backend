"""Genuine private photo/native IFC workflow; explicitly mocked model responses."""

import base64
import copy
import io
import json
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select, text

from app.accounts.models import Session
from app.assistant.provider import OpenAIProvider
from app.audit.models import AuditEvent
from app.core.db import session_factory
from app.models.storage import asset_path
from app.sitetwin.models import SiteObservation
from tests.conftest import create_project, new_client, register, write
from tests.test_assistant import login, provision
from tests.test_openai_provider import mock_transport, response_payload
from tests.test_site_registrations import base, sources


@pytest.fixture
def enabled_openai(monkeypatch):
    from pydantic import SecretStr

    from app.core.config import get_settings

    settings = get_settings()
    for name, value in {
        "ai_enabled": True,
        "ai_provider": "openai",
        "ai_model": "gpt-5.4-mini",
        "openai_api_key": SecretStr("test-only-openai-key-not-real"),
    }.items():
        monkeypatch.setattr(settings, name, value)
    return settings


@pytest.fixture(autouse=True)
def isolated_dispatch(monkeypatch):
    async def no_broker(_):
        return False

    monkeypatch.setattr("app.models.ifc_tasks.dispatch_job", no_broker)


def body(payload):
    return {
        key: copy.deepcopy(payload[key])
        for key in ("observation_id", "model_version_id", "calibration")
    } | {
        "element_ids": [payload["points"][0]["element_id"]],
        "confirm_hosted_image_transfer": True,
    }


async def review(client, project, payload):
    return await write(client, "POST", base(project) + "/review-candidates/", json=payload)


def provider_mock(monkeypatch, plan=None, envelope=None):
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json=envelope
            or response_payload(
                plan or {"assessments": [{"candidate_index": 0, "assessment": "uncertain"}]}
            ),
        )

    transport = mock_transport(respond)
    monkeypatch.setattr(
        OpenAIProvider,
        "client",
        lambda self: httpx.AsyncClient(transport=transport, base_url="https://api.openai.com"),
    )
    return calls


async def test_native_first_photo_review_transfers_only_bounded_thumbnail_and_no_domain_writes(
    client, enabled_openai, monkeypatch
):
    project, photo, model, _, payload = await sources(client)
    calls = provider_mock(monkeypatch)
    async with session_factory() as db:
        before = await db.scalar(select(func.count()).select_from(AuditEvent))
    response = await review(client, project, body(payload))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["persisted"] is False and result["review_status"] == "needs_review"
    assert result["provenance"]["photo_preview_hash"] == photo["photo"]["preview_hash"]
    assert result["provenance"]["snapshot_hash"] == model["snapshot"]["content_hash"]
    assert result["candidates"][0]["geometry_status"] == "sampled_visible"
    assert result["candidates"][0]["assessment"] == "uncertain"
    assert len(calls) == 1
    request = calls[0]
    assert request["model"] == enabled_openai.ai_model and request["store"] is False
    assert request["tools"] == [] and request["tool_choice"] == "none"
    content = request["input"][0]["content"]
    context = json.loads(content[0]["text"])
    assert set(context) == {"image_width", "image_height", "coordinate_system", "candidates"}
    assert set(context["candidates"][0]) == {"candidate_index", "ifc_class", "projected_bounds_px"}
    assert project["id"] not in json.dumps(request) and payload["calibration"][
        "provenance"
    ] not in json.dumps(request)
    raw = base64.b64decode(content[1]["image_url"].split(",", 1)[1])
    with Image.open(io.BytesIO(raw)) as image:
        assert image.size == (result["thumbnail_width"], result["thumbnail_height"])
        assert max(image.size) <= 512 and image.mode == "RGB" and not image.info
    assert content[1]["detail"] == "low"
    assert result["provider"]["options"]["thumbnail_hash"] == result["thumbnail_hash"]
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(AuditEvent)) == before
        for table in (
            "site_registrations",
            "site_registration_reviews",
            "estimate_versions",
            "schedule_runs",
            "scenario_runs",
        ):
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


async def test_consent_scope_auth_and_csrf_before_provider(client, enabled_openai, monkeypatch):
    project, _, _, _, payload = await sources(client)
    request = body(payload)
    calls = provider_mock(monkeypatch)
    for bad in (
        request | {"confirm_hosted_image_transfer": False},
        request | {"confirm_hosted_image_transfer": "true"},
        request | {"element_ids": request["element_ids"] * 2},
        request | {"observed_pixel": [1, 2]},
    ):
        assert (await review(client, project, bad)).status_code == 422
    assert (
        await client.post(base(project) + "/review-candidates/", json=request)
    ).status_code == 403
    async with new_client() as outsider:
        assert (await review(outsider, project, request)).status_code == 401
        await register(outsider, "outside@example.com")
        assert (await review(outsider, project, request)).status_code == 404
    other = await create_project(client, name="Other scope")
    assert (await review(client, other, request)).status_code == 404
    assert (
        await review(client, project, request | {"element_ids": [str(uuid4())]})
    ).status_code == 404
    assert calls == []


@pytest.mark.parametrize(
    "role,expected", [("viewer", 403), ("reviewer", 403), ("editor", 200), ("manager", 200)]
)
async def test_current_write_role(client, enabled_openai, monkeypatch, role, expected):
    project, _, _, _, payload = await sources(client)
    await provision(client, project, role)
    provider_mock(monkeypatch)
    async with new_client() as actor:
        await login(actor)
        assert (await review(actor, project, body(payload))).status_code == expected


@pytest.mark.parametrize(
    "plan",
    [
        {"assessments": []},
        {"assessments": [{"candidate_index": 1, "assessment": "uncertain"}]},
        {"assessments": [{"candidate_index": 0, "assessment": "verified"}]},
        {
            "assessments": [
                {"candidate_index": 0, "assessment": "uncertain", "observed_pixel": [1, 2]}
            ]
        },
        {"assessments": [{"candidate_index": 0, "assessment": "uncertain"}] * 2},
    ],
)
async def test_invalid_model_output_is_not_published(client, enabled_openai, monkeypatch, plan):
    project, _, _, _, payload = await sources(client)
    provider_mock(monkeypatch, plan)
    assert (await review(client, project, body(payload))).status_code == 502


@pytest.mark.parametrize("artifact", ["source", "preview"])
async def test_rechecks_photo_hash_after_inference(client, enabled_openai, monkeypatch, artifact):
    project, photo, _, _, payload = await sources(client)
    from app.sitetwin import candidate_service

    original = candidate_service.review_appearance
    provider_mock(monkeypatch)

    async def tamper(*args):
        result = await original(*args)
        async with session_factory() as db:
            row = await db.get(SiteObservation, UUID(photo["id"]))
            asset_path(str(getattr(row, artifact + "_key"))).write_bytes(b"tampered test evidence")
        return result

    monkeypatch.setattr(candidate_service, "review_appearance", tamper)
    assert (await review(client, project, body(payload))).status_code == 409


async def test_session_revoked_during_inference_is_rejected_without_locking(
    client, enabled_openai, monkeypatch
):
    project, _, _, _, payload = await sources(client)
    from app.sitetwin import candidate_service

    original = candidate_service.review_appearance
    provider_mock(monkeypatch)

    async def revoke(*args):
        result = await original(*args)
        async with session_factory() as db:
            await db.execute(text("SET LOCAL lock_timeout = '1000ms'"))
            for row in (await db.scalars(select(Session))).all():
                await db.delete(row)
            await db.commit()
        return result

    monkeypatch.setattr(candidate_service, "review_appearance", revoke)
    assert (await review(client, project, body(payload))).status_code == 401


async def test_provider_disabled_or_local_text_model_never_falls_back(
    client, enabled_openai, monkeypatch
):
    project, _, _, _, payload = await sources(client)
    calls = provider_mock(monkeypatch)
    monkeypatch.setattr(enabled_openai, "ai_enabled", False)
    assert (await review(client, project, body(payload))).status_code == 503
    monkeypatch.setattr(enabled_openai, "ai_enabled", True)
    monkeypatch.setattr(enabled_openai, "ai_provider", "ollama")
    assert (await review(client, project, body(payload))).status_code == 503
    assert calls == []


async def test_outside_camera_abstains_without_image_call(client, enabled_openai, monkeypatch):
    project, _, _, _, payload = await sources(client)
    request = body(payload)
    request["calibration"]["translation_world_to_camera_m"] = [5000, 5000, 5000]
    calls = provider_mock(monkeypatch)
    response = await review(client, project, request)
    assert response.status_code == 200, response.text
    assert response.json()["provider"] is None and response.json()["thumbnail_hash"] is None
    assert response.json()["candidates"][0]["assessment"] == "not_assessed"
    assert calls == []
