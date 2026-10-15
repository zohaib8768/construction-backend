import asyncio
import copy
import hashlib
import json
from decimal import Decimal, localcontext
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.core.db import session_factory
from app.design.generator import generate
from app.design.models import DesignSnapshot, Element
from app.design.schemas import CanonicalDesign, ConceptInput
from app.models.models import ModelVersion
from app.quantities.models import Quantity
from tests.conftest import create_project, new_client, register, write

FIXTURE_ROOT = (
    Path("/fixtures") if Path("/fixtures").is_dir() else Path(__file__).parents[1] / "fixtures"
)
FIXTURE = json.loads((FIXTURE_ROOT / "concept-baseline.json").read_text())


def concept_input(**changes):
    source = {**FIXTURE["input"], **changes}
    return {
        "name": "Reference office",
        "plot": {"width": source["plot_width_m"], "depth": source["plot_depth_m"], "unit": "m"},
        "building": {
            "footprint_width": source["footprint_width_m"],
            "footprint_depth": source["footprint_depth_m"],
            "storeys": source["storeys"],
            "floor_to_floor_height": source["floor_height_m"],
            "slab_thickness": source["slab_thickness_m"],
            "unit": "m",
            "template": "rectangular",
        },
    }


def values(design):
    return {f"{q['kind']}_{q['unit']}": q["value"] for q in design["quantities"]}


@pytest.mark.parametrize(
    "changes,expected", [({}, "expected_baseline"), (FIXTURE["scenario"], "expected_scenario")]
)
def test_reference_fixture(changes, expected):
    result = generate(ConceptInput.model_validate(concept_input(**changes)))
    assert values(result.model_dump()) == FIXTURE[expected]
    assert result.design_status == "conceptual"
    assert len(result.elements) == 6
    levels = [e for e in result.elements if e.element_type == "storey_massing"]
    assert [e.geometry.center_m[1] for e in levels] == ["1.5", "4.5"]
    slabs = [e for e in result.elements if e.element_type == "slab"]
    assert [e.geometry.center_m[1] for e in slabs] == ["0.1", "3.1"]


def test_unit_invariance_and_stable_semantic_hash():
    feet = concept_input()
    feet["plot"] = {"width": "60", "depth": "60", "unit": "ft"}
    feet["building"].update(
        footprint_width="30",
        footprint_depth="20",
        floor_to_floor_height="10",
        slab_thickness="0.5",
        unit="ft",
    )
    metres = copy.deepcopy(feet)
    metres["plot"] = {"width": "18.288", "depth": "18.288", "unit": "m"}
    metres["building"].update(
        footprint_width="9.144",
        footprint_depth="6.096",
        floor_to_floor_height="3.048",
        slab_thickness="0.1524",
        unit="m",
    )
    a, b = [generate(ConceptInput.model_validate(p)) for p in [feet, metres]]
    assert a == b
    assert a.content_hash == b.content_hash
    metres["name"] = "Renamed"
    metres["parent_version_id"] = str(uuid4())
    assert generate(ConceptInput.model_validate(metres)) == b


def test_missing_thickness_and_exact_decimal_limits():
    result = generate(ConceptInput.model_validate(concept_input(slab_thickness_m=None)))
    q = next(q for q in result.quantities if q.kind == "slab_volume")
    assert q.value is None and q.status == "unavailable" and q.inputs["slab_thickness_m"] is None
    assert all(e.element_type != "slab" for e in result.elements)
    payload = concept_input()
    payload["building"].update(
        footprint_width="2999.9999",
        footprint_depth="2999.9997",
        floor_to_floor_height="3.1234",
        slab_thickness="0.1234",
        unit="ft",
    )
    payload["plot"].update(width="1000", depth="1000")
    result = generate(ConceptInput.model_validate(payload))
    with localcontext() as ctx:
        ctx.prec = 50
        expected = (
            Decimal("2999.9999")
            * Decimal("2999.9997")
            * 2
            * Decimal("0.1234")
            * Decimal("0.3048") ** 3
        )
    assert Decimal(next(q.value for q in result.quantities if q.kind == "slab_volume")) == expected


@pytest.mark.parametrize(
    "path,value",
    [
        ("building.footprint_width", "21"),
        ("building.footprint_depth", "21"),
        ("building.storeys", 0),
        ("building.storeys", 9),
        ("building.storeys", 2.5),
        ("building.storeys", True),
        ("building.storeys", "2"),
        ("building.floor_to_floor_height", "0"),
        ("building.floor_to_floor_height", "21"),
        ("building.slab_thickness", "4"),
        ("building.slab_thickness", "0"),
        ("plot.width", "1001"),
        ("plot.depth", "0.09"),
        ("plot.width", "NaN"),
        ("plot.width", "Infinity"),
        ("plot.width", "20.00001"),
        ("plot.width", True),
        ("plot.unit", "cm"),
        ("building.template", "freeform"),
        ("building.foundation", "pile"),
        ("name", " "),
    ],
)
def test_invalid_parameters(path, value):
    payload = concept_input()
    parent, _, field = path.rpartition(".")
    target = payload[parent] if parent else payload
    target[field] = value
    with pytest.raises(ValidationError):
        ConceptInput.model_validate(payload)


def test_supported_floor_range_and_monotonic_dimensions():
    previous = Decimal(0)
    for storeys in range(1, 9):
        design = generate(ConceptInput.model_validate(concept_input(storeys=storeys)))
        area = Decimal(next(q.value for q in design.quantities if q.kind == "gross_floor_area"))
        assert area > previous
        assert len([e for e in design.elements if e.element_type == "storey_massing"]) == storeys
        previous = area
    for width in ["1", "5", "10", "12", "20"]:
        result = generate(ConceptInput.model_validate(concept_input(footprint_width_m=width)))
        assert (
            Decimal(next(q.value for q in result.quantities if q.kind == "footprint"))
            == Decimal(width) * 8
        )


async def saved_concept(client, project_id, payload=None):
    response = await write(
        client,
        "POST",
        f"/api/v1/projects/{project_id}/concept-models/",
        json=payload or concept_input(),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_preview_save_revise_immutable_canonical_and_audit(client):
    await register(client)
    project = await create_project(client)
    base = f"/api/v1/projects/{project['id']}"
    preview = await write(client, "POST", base + "/concept-models/preview/", json=concept_input())
    assert preview.status_code == 200, preview.text
    assert (await client.get(base + "/model-versions/")).json()["total"] == 0
    first = await saved_concept(client, project["id"])
    assert values(first["snapshot"]) == FIXTURE["expected_baseline"]
    assert first["snapshot"]["content_hash"] == preview.json()["content_hash"]
    reconstructed = CanonicalDesign.model_validate(first["snapshot"])
    for e in reconstructed.elements:
        assert e.id
        e.id = None
    for q in reconstructed.quantities:
        assert q.id and q.element_id
        q.id = None
        q.element_id = None
    encoded = json.dumps(
        reconstructed.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    assert hashlib.sha256(encoded).hexdigest() == first["snapshot"]["content_hash"]
    second = await saved_concept(
        client,
        project["id"],
        {**concept_input(**FIXTURE["scenario"]), "parent_version_id": first["id"]},
    )
    assert second["parent_version_id"] == first["id"] and second["ordinal"] == 2
    assert values(second["snapshot"]) == FIXTURE["expected_scenario"]
    assert second["snapshot"]["id"] != first["snapshot"]["id"]
    assert (await client.get(base + f"/model-versions/{first['id']}/")).json() == first
    listing = (await client.get(base + "/model-versions/?limit=1")).json()
    assert listing["total"] == 2 and listing["items"][0]["id"] == second["id"]
    assert (await client.get(base + "/model-versions/?offset=1&limit=1")).json()["items"][0][
        "id"
    ] == first["id"]
    assert (
        await write(client, "PUT", base + f"/model-versions/{first['id']}/", json={})
    ).status_code == 405
    async with session_factory() as db:
        events = (
            await db.scalars(select(AuditEvent).where(AuditEvent.action == "concept.created"))
        ).all()
        assert len(events) == 2
        assert events[0].details["content_hash"] == first["snapshot"]["content_hash"]
    assert (await write(client, "DELETE", base + "/")).status_code == 204
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(ModelVersion)) == 0
        assert await db.scalar(select(func.count()).select_from(Quantity)) == 0
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "concept.created")
            )
            == 2
        )


async def test_saved_original_units_missing_thickness_and_exact_numeric(client):
    await register(client)
    project = await create_project(client)
    payload = concept_input()
    payload["building"].update(
        footprint_width="20",
        footprint_depth="10",
        floor_to_floor_height="10",
        unit="ft",
        slab_thickness=None,
    )
    first = await saved_concept(client, project["id"], payload)
    assert first["snapshot"]["original_input"]["building"]["unit"] == "ft"
    assert first["snapshot"]["parameters"]["footprint_width_m"] == "6.096"
    assert (
        next(q for q in first["snapshot"]["quantities"] if q["kind"] == "slab_volume")["status"]
        == "unavailable"
    )
    payload["building"].update(
        footprint_width="2999.9999",
        footprint_depth="2999.9997",
        floor_to_floor_height="3.1234",
        slab_thickness="0.1234",
    )
    payload["plot"].update(width="1000", depth="1000")
    second = await saved_concept(client, project["id"], payload)
    assert values(second["snapshot"]) == values(
        generate(ConceptInput.model_validate(payload)).model_dump()
    )


@pytest.mark.parametrize(
    "table,column",
    [
        ("model_versions", "name"),
        ("design_snapshots", "content_hash"),
        ("elements", "name"),
        ("quantities", "method"),
    ],
)
async def test_database_rejects_updates_and_individual_deletes(client, table, column):
    await register(client)
    project = await create_project(client)
    await saved_concept(client, project["id"])
    for sql in [f"UPDATE {table} SET {column} = 'tampered'", f"DELETE FROM {table}"]:
        async with session_factory() as db:
            with pytest.raises(IntegrityError, match="immutable concept version"):
                await db.execute(text(sql))
            await db.rollback()


@pytest.mark.parametrize("table", ["design_snapshots", "elements", "quantities"])
async def test_database_rejects_late_appends(client, table):
    await register(client)
    project = await create_project(client)
    await saved_concept(client, project["id"])
    model = {"design_snapshots": DesignSnapshot, "elements": Element, "quantities": Quantity}[table]
    async with session_factory() as db:
        original = await db.scalar(select(model))
        data = {
            column.name: getattr(original, column.name)
            for column in model.__table__.columns
            if column.name not in {"id", "created_at"}
        }
        if "key" in data:
            data["key"] = "late-element"
        if "kind" in data:
            data["kind"] = "late-quantity"
        db.add(model(id=uuid4(), **data))
        with pytest.raises(IntegrityError, match="cannot append after creation"):
            await db.flush()
        await db.rollback()


async def test_invalid_api_no_partial_persistence_and_csrf(client):
    await register(client)
    project = await create_project(client)
    base = f"/api/v1/projects/{project['id']}"
    assert (await client.post(base + "/concept-models/", json=concept_input())).status_code == 403
    for suffix in ["/concept-models/", "/concept-models/preview/"]:
        response = await write(client, "POST", base + suffix, json=concept_input(storeys=9))
        assert response.status_code == 422
    assert (await client.get(base + "/model-versions/")).json()["total"] == 0


async def test_tenant_project_and_parent_version_isolation(client):
    await register(client)
    project, another = await create_project(client), await create_project(client, name="Another")
    first = await saved_concept(client, project["id"])
    other = f"/api/v1/projects/{another['id']}"
    assert (await client.get(other + f"/model-versions/{first['id']}/")).status_code == 404
    payload = {**concept_input(), "parent_version_id": first["id"]}
    for suffix in ["/concept-models/", "/concept-models/preview/"]:
        assert (await write(client, "POST", other + suffix, json=payload)).status_code == 404
    base = f"/api/v1/projects/{project['id']}"
    async with new_client() as stranger:
        await register(stranger, "stranger@example.com")
        for suffix in ["/model-versions/", f"/model-versions/{first['id']}/"]:
            assert (await stranger.get(base + suffix)).status_code == 404
        for suffix in ["/concept-models/", "/concept-models/preview/"]:
            assert (
                await write(stranger, "POST", base + suffix, json=concept_input())
            ).status_code == 404
    async with new_client() as anonymous:
        assert (await anonymous.get(base + "/model-versions/")).status_code == 401


@pytest.mark.parametrize(
    "role,can_write", [("viewer", False), ("reviewer", False), ("editor", True), ("manager", True)]
)
async def test_concept_project_roles(client, role, can_write):
    await register(client)
    project, hidden = await create_project(client), await create_project(client, name="Hidden")
    first = await saved_concept(client, project["id"])
    base = f"/api/v1/projects/{project['id']}"
    member = (
        await write(
            client,
            "POST",
            "/api/v1/auth/members",
            json={"email": "member@example.com", "password": "member-password-long"},
        )
    ).json()
    await write(client, "PUT", base + "/members/", json={"user_id": member["id"], "role": role})
    async with new_client() as other:
        await other.post(
            "/api/v1/auth/login",
            json={"email": member["email"], "password": "member-password-long"},
        )
        assert (await other.get(base + "/model-versions/")).status_code == 200
        assert (await other.get(base + f"/model-versions/{first['id']}/")).status_code == 200
        for suffix in ["/concept-models/", "/concept-models/preview/"]:
            expected = (201 if suffix == "/concept-models/" else 200) if can_write else 403
            assert (
                await write(other, "POST", base + suffix, json=concept_input())
            ).status_code == expected
            assert (
                await write(
                    other, "POST", f"/api/v1/projects/{hidden['id']}" + suffix, json=concept_input()
                )
            ).status_code == 404
        assert (
            await other.get(f"/api/v1/projects/{hidden['id']}/model-versions/")
        ).status_code == 404


async def test_concurrent_version_ordinals(client):
    await register(client)
    project = await create_project(client)
    results = await asyncio.gather(
        *[
            saved_concept(client, project["id"], concept_input(footprint_width_m=str(width)))
            for width in [10, 11, 12]
        ]
    )
    assert sorted(r["ordinal"] for r in results) == [1, 2, 3]
