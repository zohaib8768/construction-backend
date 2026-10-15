import asyncio
import copy
import csv
import hashlib
import io
import json
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.core.currencies import MINOR_UNITS
from app.core.db import session_factory
from app.estimating.csv_io import HEADERS
from app.estimating.models import EstimateLine, EstimateVersion, RateItem, RateLibrary
from tests.conftest import PROJECT, create_project, new_client, register, write
from tests.test_concept import FIXTURE_ROOT, concept_input, saved_concept

RATES = (FIXTURE_ROOT / "rates.csv").read_bytes()
GOLDEN = json.loads((FIXTURE_ROOT / "estimate-baseline.json").read_text())
ZERO = {key: "0" for key in GOLDEN["additions"]}


def base(project):
    return f"/api/v1/projects/{project['id']}"


async def upload(client, project, raw=RATES, **metadata):
    return await write(
        client,
        "POST",
        base(project) + "/rate-libraries/import/",
        files={"file": ("../../untrusted.csv", raw, "text/csv")},
        data={
            "metadata": json.dumps(
                {
                    "name": "Synthetic library",
                    "source": "fixtures/rates.csv — invented test data",
                    "region": "Pakistan",
                    "currency": project["currency"],
                    "effective_date": "2026-10-14",
                    **metadata,
                }
            )
        },
    )


async def setup(client, **concept_changes):
    await register(client)
    project = await create_project(client)
    concept = await saved_concept(client, project["id"], concept_input(**concept_changes))
    response = await upload(client, project)
    assert response.status_code == 201, response.text
    return project, concept, response.json()


def estimate_input(concept, library, **changes):
    rates = {r["cost_code"]: r["id"] for r in library["items"]}
    mappings = []
    for q in concept["snapshot"]["quantities"]:
        code = GOLDEN["mapped_quantities"].get(q["kind"])
        mappings.append(
            {
                "quantity_id": q["id"],
                "disposition": "rate" if code else "exclude",
                "rate_item_id": rates[code] if code else None,
                "reason": "Explicit synthetic fixture scope"
                if code
                else "Excluded gross measurement; avoid overlapping scopes",
            }
        )
    return {
        "name": "Synthetic reference BOQ",
        "model_version_id": concept["id"],
        "rate_library_id": library["id"],
        "mappings": mappings,
        "additions": GOLDEN["additions"],
        **changes,
    }


async def save(client, project, payload):
    response = await write(client, "POST", base(project) + "/estimates/", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def test_golden_cost_trace_and_self_contained_export(client):
    project, concept, library = await setup(client)
    assert library["source_hash"] == hashlib.sha256(RATES).hexdigest()
    assert library["is_demo_data"] and library["minor_units"] == 2
    assert {r["source_row"] for r in library["items"]} == {2, 3}
    source = await client.get(base(project) + f"/rate-libraries/{library['id']}/source/")
    assert source.content == RATES and source.headers["content-type"].startswith("text/plain")
    template = await client.get(base(project) + "/rate-libraries/template/")
    assert list(csv.reader(io.StringIO(template.text))) == [HEADERS]
    payload = estimate_input(concept, library)
    result = await save(client, project, payload)
    assert result["snapshot_id"] == concept["snapshot"]["id"]
    for key in ["direct_subtotal", "priced_subtotal"]:
        assert result[key] == GOLDEN["expected"][key]
    assert result["coverage"] == {
        "total": 4,
        "priced": 2,
        "excluded": 2,
        "unpriced": 0,
        "unavailable": 0,
        "status": "priced_scope",
    }
    for line in result["lines"]:
        assert line["id"] and line["quantity_id"] and line["element_id"]
        if line["status"] == "priced":
            assert line["amount"] == GOLDEN["expected"][line["kind"]]
            assert Decimal(line["unrounded_amount"]) == Decimal(line["quantity"]) * Decimal(
                line["unit_rate"]
            )
            assert line["rate_source_row"] and line["quantity_inputs"]
        else:
            assert line["amount"] is None
    assert {
        a["kind"]: a["amount"] for a in result["additions"] if a["kind"] in {"overhead", "tax"}
    } == {"overhead": GOLDEN["expected"]["overhead"], "tax": GOLDEN["expected"]["tax"]}
    again = await save(
        client,
        project,
        {**payload, "name": "Different label", "mappings": payload["mappings"][::-1]},
    )
    assert again["id"] != result["id"] and again["content_hash"] == result["content_hash"]
    document = await client.get(base(project) + f"/estimates/{result['id']}/export/")
    assert document.status_code == 200 and document.headers["cache-control"] == "no-store"
    assert "attachment" in document.headers["content-disposition"]
    for value in [
        "priced_subtotal",
        result["content_hash"],
        result["snapshot_id"],
        library["id"],
        "coverage",
        "exclusions",
        "settings_snapshot",
        "ROUND_HALF_UP",
        "320000.00",
        "Synthetic",
    ]:
        assert value in document.text
    async with session_factory() as db:
        assert {"rate_library.imported", "estimate.created"} <= set(
            (await db.scalars(select(AuditEvent.action))).all()
        )
        stored = await db.scalar(
            select(EstimateLine).where(EstimateLine.id == UUID(result["lines"][0]["id"]))
        )
        assert stored.result["reason"] == result["lines"][0]["reason"]


@pytest.mark.parametrize("case", GOLDEN["rounding"])
async def test_currency_minor_units_round_each_line_before_sum(client, case):
    await register(client)
    project = await create_project(client, currency=case["currency"])
    concept = await saved_concept(
        client,
        project["id"],
        concept_input(footprint_width_m="1", footprint_depth_m="1", storeys=1),
    )
    raw = RATES.decode().replace("PKR", case["currency"]).replace("2000.00", case["rate"])
    library_response = await upload(client, project, raw.encode())
    assert library_response.status_code == 201, library_response.text
    library = library_response.json()
    result = await save(client, project, estimate_input(concept, library, additions=ZERO))
    floor = next(line for line in result["lines"] if line["kind"] == "gross_floor_area")
    assert floor["amount"] == case["amount"] and floor["unrounded_amount"] == case["unrounded"]
    assert Decimal(result["direct_subtotal"]) == sum(
        (Decimal(line["amount"]) for line in result["lines"] if line["amount"] is not None),
        Decimal(0),
    )


async def test_no_price_and_missing_quantity_are_not_zero(client):
    project, concept, library = await setup(client, slab_thickness_m=None)
    payload = estimate_input(concept, library)
    floor = next(
        m
        for m in payload["mappings"]
        if m["quantity_id"]
        == next(
            q["id"] for q in concept["snapshot"]["quantities"] if q["kind"] == "gross_floor_area"
        )
    )
    floor.update(disposition="unpriced", rate_item_id=None, reason="Quote not received")
    result = await save(client, project, payload)
    assert result["coverage"] == {
        "total": 4,
        "priced": 0,
        "excluded": 2,
        "unpriced": 1,
        "unavailable": 1,
        "status": "incomplete",
    }
    assert result["direct_subtotal"] is None and result["priced_subtotal"] is None
    assert all(line["amount"] is None for line in result["lines"])
    assert all(a["amount"] is None for a in result["additions"])
    assert any("Incomplete" in w for w in result["warnings"])
    payload["mappings"][0].update(disposition="rate", rate_item_id=library["items"][1]["id"])
    # Other available priced quantities permit a subtotal while missing ones remain explicit.
    result = await save(client, project, payload)
    assert result["priced_subtotal"] is not None and result["coverage"]["status"] == "incomplete"


@pytest.mark.parametrize(
    "bad", ["-1", "NaN", "Infinity", "1e2", "1.0000001", "1000000000000000000.0", "", "True"]
)
async def test_invalid_rates_are_atomic(client, bad):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project, RATES.replace(b"2000.00", bad.encode()))
    assert response.status_code == 422
    assert (await client.get(base(project) + "/rate-libraries/")).json()["total"] == 0
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(RateItem)) == 0
        assert not (
            await db.scalars(select(AuditEvent).where(AuditEvent.action == "rate_library.imported"))
        ).all()


@pytest.mark.parametrize(
    "raw,status",
    [
        (RATES.replace(b"m3", b"ft3"), 422),
        (RATES.replace(b"FIN-001", b"conc-001"), 422),
        (RATES.replace(b"material", b"unknown"), 422),
        (RATES.replace(b"true", b"yes"), 422),
        (RATES.replace(b"PKR", b"USD", 1), 422),
        (RATES.replace(b"2026-10-14", b"2026-01-01", 1), 422),
        (RATES.replace(b"rate,effective_date", b"rate,rate"), 422),
        (RATES + b'BAD,"unterminated', 422),
        (RATES + b"BAD,x,material,m2,PKR,1,2026-10-14,true,extra\n", 422),
        (RATES.replace(b"concrete", b"\x00bad"), 422),
        (RATES + b"\xff", 422),
        (b",".join(h.encode() for h in HEADERS) + b"\n", 422),
        (b"x" * (1024 * 1024 + 1), 413),
        (
            RATES
            + b"".join(
                f"ROW{i},Example,material,m2,PKR,1,2026-10-14,true\n".encode() for i in range(499)
            ),
            413,
        ),
    ],
)
async def test_malformed_incompatible_and_bounded_csv(client, raw, status):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project, raw)
    assert response.status_code == status, response.text
    assert (await client.get(base(project) + "/rate-libraries/")).json()["total"] == 0


async def test_mapping_validation_and_no_partial_estimate(client):
    project, concept, library = await setup(client)
    original = estimate_input(concept, library)
    variants = []
    for change in [
        "duplicate",
        "omit",
        "unknown_quantity",
        "wrong_unit",
        "other_rate",
        "missing_addition",
        "float_addition",
        "negative",
        "missing_reason",
    ]:
        payload = copy.deepcopy(original)
        if change == "duplicate":
            payload["mappings"].append(payload["mappings"][0])
        if change == "omit":
            payload["mappings"].pop()
        if change == "unknown_quantity":
            payload["mappings"][0]["quantity_id"] = str(uuid4())
        if change == "wrong_unit":
            payload["mappings"][1]["rate_item_id"] = library["items"][0]["id"]
        if change == "other_rate":
            payload["mappings"][1]["rate_item_id"] = str(uuid4())
        if change == "missing_addition":
            payload["additions"].pop("tax")
        if change == "float_addition":
            payload["additions"]["tax"] = 1.1
        if change == "negative":
            payload["additions"]["tax"] = "-1"
        if change == "missing_reason":
            payload["mappings"][0]["reason"] = ""
        variants.append(payload)
    for payload in variants:
        response = await write(client, "POST", base(project) + "/estimates/", json=payload)
        assert response.status_code == 422, response.text
    assert (await client.get(base(project) + "/estimates/")).json()["total"] == 0


async def test_versions_currency_changes_and_golden_ten_twelve(client):
    project, concept, library = await setup(
        client, footprint_width_m="5", footprint_depth_m="2", storeys=1
    )
    first = await save(client, project, estimate_input(concept, library, additions=ZERO))
    floor1 = next(line for line in first["lines"] if line["kind"] == "gross_floor_area")
    next_concept = await saved_concept(
        client,
        project["id"],
        concept_input(footprint_width_m="6", footprint_depth_m="2", storeys=1),
    )
    second = await save(client, project, estimate_input(next_concept, library, additions=ZERO))
    floor2 = next(line for line in second["lines"] if line["kind"] == "gross_floor_area")
    assert [floor1["amount"], floor2["amount"]] == ["20000.00", "24000.00"]
    assert Decimal(floor2["amount"]) - Decimal(floor1["amount"]) == Decimal("4000.00")
    revised = (await upload(client, project, RATES.replace(b"2000.00", b"0"))).json()
    free = await save(client, project, estimate_input(concept, revised, additions=ZERO))
    assert (
        next(line for line in free["lines"] if line["kind"] == "gross_floor_area")["amount"]
        == "0.00"
    )
    assert free["coverage"]["priced"] == 2
    assert (await client.get(base(project) + f"/estimates/{first['id']}/")).json() == first
    assert (
        await write(client, "PUT", base(project) + "/", json={**PROJECT, "currency": "USD"})
    ).status_code == 200
    response = await write(
        client, "POST", base(project) + "/estimates/", json=estimate_input(concept, library)
    )
    assert response.status_code == 422 and "currency" in response.json()["message"]
    assert (await client.get(base(project) + f"/estimates/{first['id']}/")).json()[
        "currency"
    ] == "PKR"
    assert (await upload(client, {**project, "currency": "USD"}, RATES)).status_code == 422
    assert (
        await write(client, "POST", "/api/v1/projects/", json={**PROJECT, "currency": "ZZZ"})
    ).status_code == 422


async def test_csv_export_neutralizes_formulas_without_altering_calculation(client):
    project, concept, library = await setup(client)
    library = (
        await upload(
            client,
            project,
            RATES.replace(b"Example flooring", b'=HYPERLINK(""bad"")'),
            source="@SUM(1)",
        )
    ).json()
    payload = estimate_input(concept, library, name="=1+1")
    payload["mappings"][0]["reason"] = "  +malicious"
    result = await save(client, project, payload)
    response = await client.get(base(project) + f"/estimates/{result['id']}/export/")
    cells = [cell for row in csv.reader(io.StringIO(response.text)) for cell in row]
    assert "'=1+1" in cells and "'@SUM(1)" in cells
    assert not any(c.lstrip().startswith(("=", "+", "-", "@")) for c in cells)
    assert result["direct_subtotal"] == GOLDEN["expected"]["direct_subtotal"]


@pytest.mark.parametrize(
    "table,column",
    [
        ("rate_libraries", "source"),
        ("rate_items", "description"),
        ("estimate_versions", "name"),
        ("estimate_lines", "result"),
    ],
)
async def test_database_immutability_and_project_delete(client, table, column):
    project, concept, library = await setup(client)
    await save(client, project, estimate_input(concept, library))
    value = "'{}'::json" if column == "result" else "'tampered'"
    for sql in [f"UPDATE {table} SET {column} = {value}", f"DELETE FROM {table}"]:
        async with session_factory() as db:
            with pytest.raises(IntegrityError, match="immutable estimating version"):
                await db.execute(text(sql))
            await db.rollback()
    assert (await write(client, "DELETE", base(project) + "/")).status_code == 204
    async with session_factory() as db:
        for model in [RateLibrary, RateItem, EstimateVersion, EstimateLine]:
            assert await db.scalar(select(func.count()).select_from(model)) == 0


@pytest.mark.parametrize("model", [RateItem, EstimateLine])
async def test_no_late_appends(client, model):
    project, concept, library = await setup(client)
    await save(client, project, estimate_input(concept, library))
    async with session_factory() as db:
        original = await db.scalar(select(model))
        data = {
            c.name: getattr(original, c.name)
            for c in model.__table__.columns
            if c.name not in {"id", "created_at"}
        }
        if model is RateItem:
            data["cost_code"] = "LATE"
        db.add(model(id=uuid4(), **data))
        with pytest.raises(IntegrityError, match="cannot append after creation"):
            await db.flush()
        await db.rollback()


async def test_project_tenant_references_and_csrf_isolation(client):
    project, concept, library = await setup(client)
    result = await save(client, project, estimate_input(concept, library))
    other = await create_project(client, name="Other")
    other_concept = await saved_concept(client, other["id"])
    other_library = (await upload(client, other)).json()
    suffixes = [
        "/rate-libraries/",
        "/rate-libraries/template/",
        f"/rate-libraries/{library['id']}/",
        f"/rate-libraries/{library['id']}/source/",
        "/estimates/",
        f"/estimates/{result['id']}/",
        f"/estimates/{result['id']}/export/",
    ]
    for suffix in suffixes[2:4] + suffixes[5:]:
        assert (await client.get(base(other) + suffix)).status_code == 404
    for changes, status in [
        ({"model_version_id": other_concept["id"]}, 404),
        ({"rate_library_id": other_library["id"]}, 404),
    ]:
        response = await write(
            client,
            "POST",
            base(project) + "/estimates/",
            json=estimate_input(concept, library, **changes),
        )
        assert response.status_code == status
    other_same_project = (await upload(client, project)).json()
    payload = estimate_input(concept, library)
    payload["mappings"][1]["rate_item_id"] = other_same_project["items"][1]["id"]
    assert (
        await write(client, "POST", base(project) + "/estimates/", json=payload)
    ).status_code == 422
    assert (
        await client.post(base(project) + "/estimates/", json=estimate_input(concept, library))
    ).status_code == 403
    assert (
        await client.post(
            base(project) + "/rate-libraries/import/",
            files={"file": ("x.csv", RATES, "text/csv")},
            data={"metadata": "{}"},
        )
    ).status_code == 403
    async with new_client() as stranger:
        for suffix in suffixes:
            assert (await stranger.get(base(project) + suffix)).status_code == 401
        await register(stranger, "foreign@example.com")
        for suffix in suffixes:
            assert (await stranger.get(base(project) + suffix)).status_code == 404
        assert (await upload(stranger, project)).status_code == 404
        assert (
            await write(
                stranger,
                "POST",
                base(project) + "/estimates/",
                json=estimate_input(concept, library),
            )
        ).status_code == 404


@pytest.mark.parametrize(
    "role,can_write", [("viewer", False), ("reviewer", False), ("editor", True), ("manager", True)]
)
async def test_roles_current_membership_and_unassigned_project(client, role, can_write):
    project, concept, library = await setup(client)
    result = await save(client, project, estimate_input(concept, library))
    hidden = await create_project(client, name="Unassigned")
    member = (
        await write(
            client,
            "POST",
            "/api/v1/auth/members",
            json={"email": "member@example.com", "password": "member-password-long"},
        )
    ).json()
    assert (
        await write(
            client, "PUT", base(project) + "/members/", json={"user_id": member["id"], "role": role}
        )
    ).status_code == 200
    async with new_client() as other:
        assert (
            await other.post(
                "/api/v1/auth/login",
                json={"email": "member@example.com", "password": "member-password-long"},
            )
        ).status_code == 200
        for suffix in [
            "/rate-libraries/",
            "/rate-libraries/template/",
            f"/rate-libraries/{library['id']}/",
            f"/rate-libraries/{library['id']}/source/",
            "/estimates/",
            f"/estimates/{result['id']}/",
            f"/estimates/{result['id']}/export/",
        ]:
            assert (await other.get(base(project) + suffix)).status_code == 200
            assert (await other.get(base(hidden) + suffix)).status_code == 404
        assert (await upload(other, project)).status_code == (201 if can_write else 403)
        assert (
            await write(
                other, "POST", base(project) + "/estimates/", json=estimate_input(concept, library)
            )
        ).status_code == (201 if can_write else 403)
        assert (
            await write(client, "DELETE", base(project) + f"/members/{member['id']}/")
        ).status_code == 204
        assert (
            await other.get(base(project) + f"/estimates/{result['id']}/export/")
        ).status_code == 404


async def test_concurrent_versions_and_pagination(client):
    project, concept, library = await setup(client)
    responses = await asyncio.gather(*(upload(client, project) for _ in range(3)))
    assert sorted(r.json()["ordinal"] for r in responses) == [2, 3, 4]
    payload = estimate_input(concept, library)
    versions = await asyncio.gather(*(save(client, project, payload) for _ in range(3)))
    assert sorted(v["ordinal"] for v in versions) == [1, 2, 3]
    for suffix, total in [("/rate-libraries/", 4), ("/estimates/", 3)]:
        page = (await client.get(base(project) + suffix + "?limit=1&offset=1")).json()
        assert page["total"] == total and len(page["items"]) == 1
        assert (await client.get(base(project) + suffix + "?limit=101")).status_code == 422


async def test_line_rounding_and_large_exact_decimal_storage(client):
    project, concept, library = await setup(
        client, footprint_width_m="1", footprint_depth_m="1", storeys=1
    )
    library = (await upload(client, project, RATES.replace(b"2000.00", b"0.005"))).json()
    payload = estimate_input(concept, library, additions=ZERO)
    for mapping in payload["mappings"]:
        if mapping["disposition"] == "rate":
            mapping.update(disposition="exclude", rate_item_id=None)
    for kind in ["footprint", "gross_floor_area"]:
        quantity = next(q for q in concept["snapshot"]["quantities"] if q["kind"] == kind)
        mapping = next(m for m in payload["mappings"] if m["quantity_id"] == quantity["id"])
        mapping.update(
            disposition="rate",
            rate_item_id=library["items"][1]["id"],
            reason="Explicit test scopes; rounding fixture",
        )
    rounded = await save(client, project, payload)
    assert rounded["direct_subtotal"] == "0.02"  # Not 0.01 from rounding the raw aggregate.
    from decimal import localcontext

    large_payload = concept_input(
        footprint_width_m="999.9999",
        footprint_depth_m="999.9997",
        storeys=8,
        slab_thickness_m="0.1234",
    )
    large_payload["plot"].update(width="1000", depth="1000")
    large_concept = await saved_concept(client, project["id"], large_payload)
    large_library = (
        await upload(client, project, RATES.replace(b"2000.00", b"999999999999999999.999999"))
    ).json()
    result = await save(
        client, project, estimate_input(large_concept, large_library, additions=ZERO)
    )
    floor = next(line for line in result["lines"] if line["kind"] == "gross_floor_area")
    with localcontext() as context:
        context.prec = 100
        assert Decimal(floor["unrounded_amount"]) == Decimal(floor["quantity"]) * Decimal(
            "999999999999999999.999999"
        )
    assert (await client.get(base(project) + f"/estimates/{result['id']}/")).json() == result


async def test_database_rejects_cross_project_snapshot_and_rate_refs(client):
    project, concept, library = await setup(client)
    result = await save(client, project, estimate_input(concept, library))
    other = await create_project(client)
    async with session_factory() as db:
        original = await db.get(EstimateVersion, UUID(result["id"]))
        data = {
            c.name: getattr(original, c.name)
            for c in EstimateVersion.__table__.columns
            if c.name not in {"id", "created_at", "created_txid"}
        }
        data["project_id"] = UUID(other["id"])
        db.add(EstimateVersion(id=uuid4(), **data))
        with pytest.raises(IntegrityError, match="references must belong to its project"):
            await db.flush()
        await db.rollback()


async def test_metadata_encoding_mime_and_legacy_currency_errors(client):
    await register(client)
    project = await create_project(client)
    for metadata in [
        "not-json",
        "{}",
        json.dumps(
            {
                "name": "x",
                "source": "bad\u0000source",
                "region": "x",
                "currency": "PKR",
                "effective_date": "2026-10-14",
            }
        ),
        json.dumps(
            {
                "name": "x",
                "source": "x",
                "region": "x",
                "currency": "PKR",
                "effective_date": 20261014,
            }
        ),
        json.dumps(
            {
                "name": "x",
                "source": "x",
                "region": "x",
                "currency": "ZZZ",
                "effective_date": "2026-10-14",
            }
        ),
    ]:
        response = await write(
            client,
            "POST",
            base(project) + "/rate-libraries/import/",
            files={"file": ("rates.csv", RATES, "text/csv")},
            data={"metadata": metadata},
        )
        assert response.status_code == 422
    response = await write(
        client,
        "POST",
        base(project) + "/rate-libraries/import/",
        files={"file": ("rates.csv", RATES, "application/octet-stream")},
        data={
            "metadata": json.dumps(
                {
                    "name": "x",
                    "source": "x",
                    "region": "x",
                    "currency": "PKR",
                    "effective_date": "2026-10-14",
                }
            )
        },
    )
    assert response.status_code == 415
    # A P00 legacy identifier stays readable so it can be corrected explicitly.
    async with session_factory() as db:
        await db.execute(
            text("UPDATE projects SET currency = 'ZZZ' WHERE id = :id"), {"id": UUID(project["id"])}
        )
        await db.commit()
    assert (await client.get(base(project) + "/")).json()["currency"] == "ZZZ"
    assert (await write(client, "PUT", base(project) + "/", json=PROJECT)).status_code == 200


async def test_rate_version_retains_currency_rules_after_catalog_change(client, monkeypatch):
    project, concept, library = await setup(client)
    first = await save(client, project, estimate_input(concept, library))
    monkeypatch.delitem(MINOR_UNITS, "PKR")
    historical = await client.get(base(project) + f"/rate-libraries/{library['id']}/")
    assert historical.status_code == 200 and historical.json()["minor_units"] == 2
    second = await save(client, project, estimate_input(concept, library))
    assert (
        second["minor_units"] == first["minor_units"]
        and second["content_hash"] == first["content_hash"]
    )
    assert second["priced_subtotal"] == GOLDEN["expected"]["priced_subtotal"]
    assert (await upload(client, project)).status_code == 422
