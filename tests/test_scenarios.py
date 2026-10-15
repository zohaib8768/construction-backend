import asyncio
import copy
import json
from decimal import Decimal, localcontext
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.core.db import Base, session_factory
from app.scenarios.calculator import calculate
from app.scenarios.schemas import BaselineRead, ScenarioInput
from tests.conftest import PROJECT, create_project, new_client, register, write
from tests.test_concept import FIXTURE_ROOT, concept_input, saved_concept
from tests.test_estimating import (
    RATES,
    ZERO,
    estimate_input,
)
from tests.test_estimating import (
    save as save_estimate,
)
from tests.test_estimating import (
    upload as upload_rates,
)
from tests.test_scheduling import (
    ACTIVITIES,
    CALENDAR,
    run_input,
)
from tests.test_scheduling import (
    save as save_schedule,
)
from tests.test_scheduling import (
    upload as upload_activities,
)

GOLDEN = json.loads((FIXTURE_ROOT / "scenario-baseline.json").read_text())


def base(project):
    return f"/api/v1/projects/{project['id']}"


async def frozen_baseline(client, project, concept, estimate, schedule, **changes):
    response = await write(
        client,
        "POST",
        base(project) + "/baselines/",
        json=dict(
            name="Synthetic reference baseline",
            model_version_id=concept["id"],
            estimate_id=estimate["id"],
            schedule_run_id=schedule["id"],
        )
        | changes,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def setup(
    client,
    *,
    productivity=False,
    raw_rates=RATES,
    concept_changes=None,
    missing_duration=False,
    unpriced=False,
    additions=None,
):
    await register(client)
    project = await create_project(client)
    concept = await saved_concept(client, project["id"], concept_input(**(concept_changes or {})))
    library_response = await upload_rates(client, project, raw_rates)
    assert library_response.status_code == 201, library_response.text
    library = library_response.json()
    estimate_payload = estimate_input(concept, library)
    if additions is not None:
        estimate_payload["additions"] = additions
    if unpriced:
        for mapping in estimate_payload["mappings"]:
            if mapping["disposition"] == "rate":
                mapping.update(
                    disposition="unpriced", rate_item_id=None, reason="No synthetic quote"
                )
    estimate = await save_estimate(client, project, estimate_payload)
    raw = (
        ACTIVITIES.replace(b"Procurement,2", b"Procurement,")
        if productivity or missing_duration
        else ACTIVITIES
    )
    graph_response = await upload_activities(client, project, raw)
    assert graph_response.status_code == 201, graph_response.text
    graph = graph_response.json()
    calendar_response = await write(client, "POST", base(project) + "/calendars/", json=CALENDAR)
    assert calendar_response.status_code == 201, calendar_response.text
    calendar = calendar_response.json()
    schedule_payload = run_input(graph, calendar)
    if productivity:
        activity = next(
            a for a in graph["activities"] if a["key"] == GOLDEN["productivity"]["activity_key"]
        )
        quantity = next(
            q
            for q in concept["snapshot"]["quantities"]
            if q["kind"] == GOLDEN["productivity"]["quantity_kind"]
        )
        schedule_payload.update(
            model_version_id=concept["id"],
            duration_mappings=[
                dict(
                    activity_id=activity["id"],
                    quantity_id=quantity["id"],
                    unit=GOLDEN["productivity"]["unit"],
                    daily_productivity=GOLDEN["productivity"]["daily_productivity"],
                    reason=GOLDEN["productivity"]["reason"],
                )
            ],
        )
    schedule = await save_schedule(client, project, schedule_payload)
    baseline = await frozen_baseline(client, project, concept, estimate, schedule)
    return dict(
        project=project,
        concept=concept,
        library=library,
        estimate=estimate,
        graph=graph,
        calendar=calendar,
        schedule=schedule,
        baseline=baseline,
    )


def width(value="12", **changes):
    return (
        dict(
            operation="concept_dimension_update",
            footprint_width=value,
            unit="m",
            reason="Explicit synthetic footprint change",
        )
        | changes
    )


def rate_change(state, value="2500", **changes):
    item = next(r for r in state["library"]["items"] if r["cost_code"] == "FIN-001")
    return (
        dict(
            operation="rate_override",
            rate_item_id=item["id"],
            unit_rate=value,
            reason="Explicit invented alternative price",
        )
        | changes
    )


def duration_change(state, value=6, **changes):
    item = next(a for a in state["graph"]["activities"] if a["key"] == "C")
    return (
        dict(
            operation="activity_duration_override",
            activity_id=item["id"],
            duration_workdays=value,
            reason="Explicit invented alternative duration",
        )
        | changes
    )


def scenario_input(state, changes=None, **overrides):
    return (
        dict(
            name="Synthetic reviewed alternative",
            baseline_id=state["baseline"]["id"],
            changes=[] if changes is None else changes,
        )
        | overrides
    )


async def save(client, state, changes=None, **overrides):
    response = await write(
        client,
        "POST",
        base(state["project"]) + "/scenarios/",
        json=scenario_input(state, changes, **overrides),
    )
    assert response.status_code == 201, response.text
    return response.json()


def quantities(result):
    return {q["kind"]: q["value"] for q in result["proposed_concept"]["quantities"]}


def metric(result, key):
    prefix = (
        "cost"
        if key in {"priced_subtotal", "direct_subtotal"}
        else "schedule"
        if key == "project_duration_workdays"
        else "quantity"
    )
    return next(m for m in result["metrics"] if m["key"] == f"{prefix}:{key}")


async def test_width_fixture_recomputes_exact_quantities_cost_and_productivity_cpm(client):
    state = await setup(client, productivity=True)
    original = copy.deepcopy(state)
    result = await save(client, state, [width(GOLDEN["width_12"]["footprint_width_m"])])
    expected = GOLDEN["width_12"]
    assert quantities(result) == expected["quantities"]
    assert result["proposed_estimate"]["direct_subtotal"] == expected["direct_subtotal"]
    assert result["proposed_estimate"]["priced_subtotal"] == expected["priced_subtotal"]
    assert result["proposed_schedule"]["project_duration_workdays"] == expected["duration_workdays"]
    assert result["proposed_schedule"]["critical_activities"] == expected["critical_activities"]
    c = next(line for line in result["proposed_schedule"]["lines"] if line["key"] == "C")
    assert c["duration_workdays"] == 7 and c["evidence"]["quantity"] == "192"
    for kind, delta in expected["quantity_deltas"].items():
        change = metric(result, kind)
        assert Decimal(change["delta"]) == Decimal(delta) and change["status"] == "available"
        assert change["evidence"] and change["method"]
    cost = metric(result, "priced_subtotal")
    assert cost["delta"] == expected["priced_subtotal_delta"]
    assert Decimal(cost["percent_change"]) == Decimal(expected["priced_subtotal_percent"])
    assert cost["percentage_status"] == "available"
    duration = metric(result, "project_duration_workdays")
    assert Decimal(duration["delta"]) == expected["duration_delta_workdays"]
    assert duration["percent_change"] == "9.0909"
    assert result["top_cost_contributors"] and result["top_schedule_contributors"]
    assert all(e["id"] is None for e in result["proposed_concept"]["elements"])
    assert all(q["id"] is None for q in result["proposed_concept"]["quantities"])
    for suffix, value in [
        (f"/model-versions/{state['concept']['id']}/", original["concept"]),
        (f"/estimates/{state['estimate']['id']}/", original["estimate"]),
        (f"/schedule-runs/{state['schedule']['id']}/", original["schedule"]),
        (f"/baselines/{state['baseline']['id']}/", original["baseline"]),
    ]:
        assert (await client.get(base(state["project"]) + suffix)).json() == value
    assert (await client.get(base(state["project"]) + "/model-versions/")).json()["total"] == 1
    assert (await client.get(base(state["project"]) + "/estimates/")).json()["total"] == 1
    assert (await client.get(base(state["project"]) + "/schedule-runs/")).json()["total"] == 1


async def test_price_override_only_recomputes_mapped_cost_and_preserves_sources(client):
    state = await setup(client)
    result = await save(client, state, [rate_change(state)])
    assert quantities(result) == GOLDEN["baseline"]["quantities"]
    assert (
        result["proposed_estimate"]["priced_subtotal"] == GOLDEN["rate_override"]["priced_subtotal"]
    )
    assert (
        metric(result, "priced_subtotal")["delta"]
        == GOLDEN["rate_override"]["priced_subtotal_delta"]
    )
    assert result["proposed_schedule"]["project_duration_workdays"] == 10
    floor = next(
        line for line in result["proposed_estimate"]["lines"] if line["kind"] == "gross_floor_area"
    )
    assert floor["unit_rate"] == "2500" and floor["amount"] == "400000.00"
    library = (
        await client.get(base(state["project"]) + f"/rate-libraries/{state['library']['id']}/")
    ).json()
    assert library == state["library"]


@pytest.mark.parametrize(
    "duration,expected,critical",
    [(4, 10, ["A", "B", "D"]), (6, 11, ["A", "C", "D"]), (0, 10, ["A", "B", "D"])],
)
async def test_activity_override_recalculates_cpm_with_noncritical_float(
    client, duration, expected, critical
):
    state = await setup(client)
    result = await save(client, state, [duration_change(state, duration)])
    assert result["proposed_schedule"]["project_duration_workdays"] == expected
    assert result["proposed_schedule"]["critical_activities"] == critical
    assert result["proposed_estimate"]["priced_subtotal"] == state["estimate"]["priced_subtotal"]
    assert quantities(result) == GOLDEN["baseline"]["quantities"]
    c = next(line for line in result["proposed_schedule"]["lines"] if line["key"] == "C")
    assert c["duration_workdays"] == duration


async def test_duration_override_explicitly_replaces_quantity_productivity(client):
    state = await setup(client, productivity=True)
    result = await save(client, state, [width(), duration_change(state, 2)])
    assert result["proposed_schedule"]["project_duration_workdays"] == 10
    c = next(line for line in result["proposed_schedule"]["lines"] if line["key"] == "C")
    assert c["duration_workdays"] == 2 and c["quantity_id"] is None
    assert any("override" in warning.lower() for warning in result["warnings"] + c["warnings"])


async def test_combined_changes_and_decreased_values_have_signed_deltas(client):
    state = await setup(client, productivity=True)
    combined = await save(client, state, [width(), rate_change(state), duration_change(state, 2)])
    reordered = await save(client, state, [duration_change(state, 2), rate_change(state), width()])
    assert reordered["content_hash"] == combined["content_hash"]
    assert combined["proposed_estimate"]["priced_subtotal"] == "1435200.00"
    assert combined["proposed_schedule"]["project_duration_workdays"] == 10
    reduced = await save(
        client, state, [width("8"), rate_change(state, "0"), duration_change(state, 0)]
    )
    assert Decimal(metric(reduced, "gross_floor_area")["delta"]) == -32
    assert Decimal(metric(reduced, "priced_subtotal")["delta"]) < 0
    assert Decimal(metric(reduced, "project_duration_workdays")["delta"]) == -1


async def test_deterministic_noop_replay_hash_and_historical_project_context(client):
    state = await setup(client)
    unchanged = await save(client, state, [])
    assert all(Decimal(m["delta"]) == 0 for m in unchanged["metrics"] if m["delta"] is not None)
    changed = await save(client, state, [width()], name="First label")
    again = await save(client, state, [width()], name="Different presentation label")
    assert changed["id"] != again["id"] and changed["content_hash"] == again["content_hash"]
    assert changed["engine_version"] and changed["content_hash"] != unchanged["content_hash"]
    report = await client.get(base(state["project"]) + f"/scenarios/{changed['id']}/report/")
    assert (
        await write(
            client,
            "PUT",
            base(state["project"]) + "/",
            json=PROJECT
            | {
                "currency": "USD",
                "timezone": "UTC",
                "calendar": {"working_weekdays": [0], "hours_per_day": 4},
            },
        )
    ).status_code == 200
    assert (
        await client.get(base(state["project"]) + f"/baselines/{state['baseline']['id']}/")
    ).json() == state["baseline"]
    assert (
        await client.get(base(state["project"]) + f"/scenarios/{changed['id']}/")
    ).json() == changed
    assert (
        await client.get(base(state["project"]) + f"/scenarios/{changed['id']}/report/")
    ).content == report.content
    replay = await save(client, state, [width()])
    assert replay["content_hash"] == changed["content_hash"]
    assert replay["proposed_estimate"]["currency"] == "PKR"


async def test_missing_quantities_prices_and_durations_remain_unavailable(client):
    state = await setup(
        client, concept_changes={"slab_thickness_m": None}, missing_duration=True, unpriced=True
    )
    result = await save(client, state, [width()])
    assert result["status"] == "needs_review"
    assert quantities(result)["slab_volume"] is None
    assert result["proposed_estimate"]["priced_subtotal"] is None
    assert result["proposed_schedule"]["project_duration_workdays"] is None
    assert result["proposed_schedule"]["project_finish_date"] is None
    for key in ["slab_volume", "priced_subtotal", "project_duration_workdays"]:
        value = metric(result, key)
        assert value["status"] == "unavailable" and value["delta"] is None
        assert value["percent_change"] is None and value["percentage_status"] == "unavailable"
    assert result["warnings"]
    unsupported = await write(
        client,
        "POST",
        base(state["project"]) + "/scenarios/",
        json=scenario_input(state, [width(slab_thickness="0.2")]),
    )
    assert unsupported.status_code == 422 and "unsupported" in unsupported.text.lower()


async def test_zero_baseline_cost_has_no_percentage_denominator(client):
    raw = RATES.replace(b"20000.00", b"0").replace(b"2000.00", b"0")
    state = await setup(client, raw_rates=raw, additions=ZERO)
    result = await save(client, state, [rate_change(state, "1")])
    cost = metric(result, "priced_subtotal")
    assert cost["baseline"] == "0.00" and cost["proposed"] == "160.00"
    assert cost["delta"] == "160.00" and cost["percent_change"] is None
    assert cost["status"] == "available" and cost["percentage_status"] == "not_applicable"


async def test_large_money_delta_preserves_exact_decimal_beyond_default_precision(client):
    state = await setup(
        client,
        concept_changes=dict(
            plot_width_m="1000",
            plot_depth_m="1000",
            footprint_width_m="999.9999",
            footprint_depth_m="999.9999",
            storeys=8,
            floor_height_m="20",
            slab_thickness_m="20",
        ),
        additions={key: "1000" for key in ZERO},
    )
    result = await save(client, state, [rate_change(state, "999999999999999999.111111")])
    cost = metric(result, "priced_subtotal")
    with localcontext() as context:
        context.prec = 100
        assert Decimal(cost["delta"]) == Decimal(cost["proposed"]) - Decimal(cost["baseline"])
    assert len(Decimal(cost["proposed"]).as_tuple().digits) > 28
    with localcontext() as context:
        context.prec = 28
        assert Decimal(cost["delta"]) != Decimal(cost["proposed"]) - Decimal(cost["baseline"])


async def test_source_unit_policy_and_storey_geometry_correspondence(client):
    state = await setup(client)
    rejected = await write(
        client,
        "POST",
        base(state["project"]) + "/scenarios/",
        json=scenario_input(state, [width("40", unit="ft")]),
    )
    assert rejected.status_code == 422
    increased = await save(client, state, [width("10", storeys=3)])
    assert Decimal(quantities(increased)["gross_floor_area"]) == 240
    assert increased["added_element_keys"] and not increased["removed_element_keys"]
    assert state["baseline"]["concept"]["snapshot"]["original_input"]["building"]["unit"] == "m"
    feet = concept_input()
    feet["plot"] = dict(width="60", depth="60", unit="ft")
    feet["building"].update(
        footprint_width="30",
        footprint_depth="20",
        floor_to_floor_height="10",
        slab_thickness="0.5",
        unit="ft",
    )
    concept = await saved_concept(client, state["project"]["id"], feet)
    estimate = await save_estimate(
        client, state["project"], estimate_input(concept, state["library"])
    )
    baseline = await frozen_baseline(client, state["project"], concept, estimate, state["schedule"])
    feet_state = state | dict(concept=concept, estimate=estimate, baseline=baseline)
    proposed = await save(client, feet_state, [width("32", unit="ft")])
    assert proposed["proposed_concept"]["parameters"]["footprint_width_m"] == "9.7536"
    assert proposed["baseline"]["concept"]["snapshot"]["original_input"]["building"]["unit"] == "ft"


async def test_pinned_currency_rules_survive_runtime_catalog_deletion(client, monkeypatch):
    import app.core.currencies as currencies

    state = await setup(client)
    monkeypatch.delitem(currencies.MINOR_UNITS, "PKR")
    result = await save(client, state, [width()])
    assert result["proposed_estimate"]["currency"] == "PKR"
    assert result["proposed_estimate"]["minor_units"] == state["estimate"]["minor_units"]
    assert (
        result["proposed_estimate"]["currency_rules_version"]
        == state["estimate"]["currency_rules_version"]
    )


async def test_unavailable_pinned_engine_is_explicit_409_without_saved_scenario(
    client, monkeypatch
):
    import app.scenarios.calculator as engine

    state = await setup(client)
    baseline = BaselineRead.model_validate(state["baseline"])
    baseline.schedule.engine_version = "unsupported-engine/0"
    with pytest.raises(HTTPException) as unavailable:
        calculate(baseline, ScenarioInput.model_validate(scenario_input(state, [width()])))
    assert unavailable.value.status_code == 409
    available_engine = engine.DESIGN_ENGINE
    monkeypatch.setattr(engine, "DESIGN_ENGINE", "unavailable-engine/0")
    response = await write(
        client,
        "POST",
        base(state["project"]) + "/scenarios/",
        json=scenario_input(state, [width()]),
    )
    assert response.status_code == 409
    monkeypatch.setattr(engine, "DESIGN_ENGINE", available_engine)
    original_generate = engine.generate

    def drifted_generate(payload):
        result = original_generate(payload)
        result.content_hash = "0" * 64
        return result

    monkeypatch.setattr(engine, "generate", drifted_generate)
    response = await write(
        client,
        "POST",
        base(state["project"]) + "/scenarios/",
        json=scenario_input(state, [width()]),
    )
    assert response.status_code == 409
    assert (await client.get(base(state["project"]) + "/scenarios/")).json()["total"] == 0
    assert (
        await client.get(base(state["project"]) + f"/baselines/{state['baseline']['id']}/")
    ).json() == state["baseline"]
    async with session_factory() as db:
        assert not (
            await db.scalars(select(AuditEvent).where(AuditEvent.action == "scenario.created"))
        ).all()


@pytest.mark.parametrize(
    "operation",
    [
        "material_substitution",
        "IFC_geometry_translate",
        "add_floor_to_IFC",
        "structural_change",
        "free_text_edit",
    ],
)
async def test_unsupported_operations_are_explicit_and_atomic(client, operation):
    state = await setup(client)
    response = await write(
        client,
        "POST",
        base(state["project"]) + "/scenarios/",
        json=scenario_input(
            state, [dict(operation=operation, reason="Synthetic unsupported test")]
        ),
    )
    assert response.status_code == 422 and "unsupported" in response.text.lower()
    assert (await client.get(base(state["project"]) + "/scenarios/")).json()["total"] == 0
    async with session_factory() as db:
        assert not (
            await db.scalars(select(AuditEvent).where(AuditEvent.action == "scenario.created"))
        ).all()


async def test_strict_change_validation_bounds_duplicates_and_reference_scope(client):
    state = await setup(client)
    variants = [
        [width("1001")],
        [width("25")],
        [width(True)],
        [width("NaN")],
        [width("1e2")],
        [width("12.00001")],
        [width(footprint_depth=None)],
        [width(slab_thickness=None)],
        [width(storeys=True)],
        [width(storeys=9)],
        [width(reason="")],
        [width(extra="unsupported")],
        [width(), width("13")],
        [rate_change(state, "-1")],
        [rate_change(state, 2500)],
        [rate_change(state, "1.0000001")],
        [rate_change(state, rate_item_id=str(uuid4()))],
        [rate_change(state), rate_change(state, "3000")],
        [duration_change(state, -1)],
        [duration_change(state, True)],
        [duration_change(state, 1.5)],
        [duration_change(state, 10001)],
        [duration_change(state, activity_id=str(uuid4()))],
        [duration_change(state), duration_change(state, 4)],
    ]
    for changes in variants:
        response = await write(
            client,
            "POST",
            base(state["project"]) + "/scenarios/",
            json=scenario_input(state, changes),
        )
        assert response.status_code == 422, response.text
    for malformed in [
        scenario_input(state, [width()]) | {"extra": "bad"},
        scenario_input(state, [width()] * 21),
        scenario_input(
            state, [dict(operation="concept_dimension_update", unit="m", reason="No field")]
        ),
    ]:
        assert (
            await write(client, "POST", base(state["project"]) + "/scenarios/", json=malformed)
        ).status_code == 422
    assert (await client.get(base(state["project"]) + "/scenarios/")).json()["total"] == 0


async def test_frozen_baseline_rejects_incoherent_project_and_snapshot_references(client):
    state = await setup(client, productivity=True)
    second = await saved_concept(client, state["project"]["id"])
    other = await create_project(client)
    foreign_concept = await saved_concept(client, other["id"])
    original = dict(
        name="Invalid baseline",
        model_version_id=state["concept"]["id"],
        estimate_id=state["estimate"]["id"],
        schedule_run_id=state["schedule"]["id"],
    )
    for changes, status in [
        (dict(model_version_id=second["id"]), 422),
        (dict(model_version_id=foreign_concept["id"]), 404),
        (dict(estimate_id=str(uuid4())), 404),
        (dict(schedule_run_id=str(uuid4())), 404),
    ]:
        response = await write(
            client, "POST", base(state["project"]) + "/baselines/", json=original | changes
        )
        assert response.status_code == status, response.text
    assert (
        await write(client, "POST", base(other) + "/baselines/", json=original)
    ).status_code == 404
    other_estimate = await save_estimate(
        client, state["project"], estimate_input(second, state["library"])
    )
    bad = original | {"model_version_id": second["id"], "estimate_id": other_estimate["id"]}
    assert (
        await write(client, "POST", base(state["project"]) + "/baselines/", json=bad)
    ).status_code == 422
    assert (await client.get(base(state["project"]) + "/baselines/")).json()["total"] == 1
    other_library = (await upload_rates(client, state["project"])).json()
    wrong_rate = rate_change(state, rate_item_id=other_library["items"][0]["id"])
    assert (
        await write(
            client,
            "POST",
            base(state["project"]) + "/scenarios/",
            json=scenario_input(state, [wrong_rate]),
        )
    ).status_code == 422


async def test_self_contained_report_html_is_escaped_json_exact_and_no_store(client):
    state = await setup(client, productivity=True)
    result = await save(
        client,
        state,
        [width(reason="<script>alert('change')</script>")],
        name="<script>alert('name')</script>",
    )
    path = base(state["project"]) + f"/scenarios/{result['id']}/report/"
    html = await client.get(path + "?format=html")
    assert html.status_code == 200 and html.headers["content-type"].startswith("text/html")
    assert (
        html.headers["cache-control"] == "no-store"
        and "attachment" in html.headers["content-disposition"]
    )
    assert html.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in html.headers["content-security-policy"]
    assert "<script>alert(" not in html.text and "&lt;script&gt;" in html.text
    for value in [
        result["content_hash"],
        state["baseline"]["content_hash"],
        result["engine_version"],
        state["concept"]["snapshot"]["id"],
        state["library"]["id"],
        state["graph"]["id"],
        state["calendar"]["id"],
        "1324800.00",
        "220800.00",
        "Synthetic",
        "conceptual",
    ]:
        assert value in html.text
    document = await client.get(path + "?format=json")
    assert document.status_code == 200 and document.headers["content-type"].startswith(
        "application/json"
    )
    exported = document.json()
    assert exported["scenario"] == result and exported["report_version"] == result["report_version"]
    assert exported["provenance"]["baseline_hash"] == state["baseline"]["content_hash"]
    assert exported["provenance"]["scenario_hash"] == result["content_hash"]
    assert (await client.get(path + "?format=pdf")).status_code == 422


@pytest.mark.parametrize(
    "role,can_write", [("viewer", False), ("reviewer", False), ("editor", True), ("manager", True)]
)
async def test_all_routes_roles_tenant_unassigned_and_revoked_report_scope(client, role, can_write):
    state = await setup(client)
    project = state["project"]
    result = await save(client, state, [width()])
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
    routes = [
        "/baselines/",
        f"/baselines/{state['baseline']['id']}/",
        "/scenarios/",
        f"/scenarios/{result['id']}/",
        f"/scenarios/{result['id']}/report/?format=html",
        f"/scenarios/{result['id']}/report/?format=json",
    ]
    baseline_payload = dict(
        name="Member baseline",
        model_version_id=state["concept"]["id"],
        estimate_id=state["estimate"]["id"],
        schedule_run_id=state["schedule"]["id"],
    )
    writes = [("/baselines/", baseline_payload), ("/scenarios/", scenario_input(state, [width()]))]
    async with new_client() as member_client:
        assert (
            await member_client.post(
                "/api/v1/auth/login",
                json={"email": "member@example.com", "password": "member-password-long"},
            )
        ).status_code == 200
        for route in routes:
            assert (await member_client.get(base(project) + route)).status_code == 200
            assert (await member_client.get(base(hidden) + route)).status_code == 404
        for route, payload in writes:
            assert (
                await write(member_client, "POST", base(project) + route, json=payload)
            ).status_code == (201 if can_write else 403)
        assert (
            await write(client, "DELETE", base(project) + f"/members/{member['id']}/")
        ).status_code == 204
        for route in routes:
            assert (await member_client.get(base(project) + route)).status_code == 404
    async with new_client() as stranger:
        for route in routes:
            assert (await stranger.get(base(project) + route)).status_code == 401
        await register(stranger, "stranger@example.com")
        for route in routes:
            assert (await stranger.get(base(project) + route)).status_code == 404
        for route, payload in writes:
            assert (
                await write(stranger, "POST", base(project) + route, json=payload)
            ).status_code == 404


async def test_cross_project_scenario_baseline_csrf_pagination_and_concurrent_ordinals(client):
    state = await setup(client)
    other = await create_project(client)
    assert (
        await write(
            client, "POST", base(other) + "/scenarios/", json=scenario_input(state, [width()])
        )
    ).status_code == 404
    assert (
        await write(
            client,
            "POST",
            base(state["project"]) + "/scenarios/",
            json=scenario_input(state, [width()], baseline_id=str(uuid4())),
        )
    ).status_code == 404
    assert (
        await client.post(
            base(state["project"]) + "/scenarios/", json=scenario_input(state, [width()])
        )
    ).status_code == 403
    versions = await asyncio.gather(
        *(save(client, state, [width()], name=f"Concurrent {index}") for index in range(3)),
        return_exceptions=True,
    )
    assert all(isinstance(version, dict) for version in versions), versions
    assert sorted(version["ordinal"] for version in versions) == [1, 2, 3]
    assert len({version["content_hash"] for version in versions}) == 1
    for suffix in [
        f"/baselines/{state['baseline']['id']}/",
        f"/scenarios/{versions[0]['id']}/",
        f"/scenarios/{versions[0]['id']}/report/",
    ]:
        assert (await client.get(base(other) + suffix)).status_code == 404
    for suffix, total in [("/baselines/", 1), ("/scenarios/", 3)]:
        page = (await client.get(base(state["project"]) + suffix + "?limit=1&offset=0")).json()
        assert page["total"] == total and len(page["items"]) == 1
        assert (await client.get(base(state["project"]) + suffix + "?limit=101")).status_code == 422


async def test_database_immutable_baseline_scenario_scope_cascade_and_transactional_audit(client):
    state = await setup(client)
    result = await save(client, state, [width()])
    models = [Base.metadata.tables[name] for name in ["baselines", "scenario_runs"]]
    async with session_factory() as db:
        actions = (await db.scalars(select(AuditEvent.action))).all()
        assert "baseline.created" in actions and "scenario.created" in actions
        for table in models:
            for operation in [f"UPDATE {table.name} SET id=id", f"DELETE FROM {table.name}"]:
                with pytest.raises(IntegrityError):
                    await db.execute(text(operation))
                await db.rollback()
        scenario_row = (
            (await db.execute(select(models[1]).where(models[1].c.id == UUID(result["id"]))))
            .mappings()
            .one()
        )
        other = await create_project(client)
        clone = {
            key: value
            for key, value in scenario_row.items()
            if key not in {"id", "created_at", "created_txid"}
        }
        clone.update(id=uuid4(), project_id=UUID(other["id"]))
        with pytest.raises(IntegrityError):
            await db.execute(models[1].insert().values(**clone))
        await db.rollback()
        baseline_row = (
            (
                await db.execute(
                    select(models[0]).where(models[0].c.id == UUID(state["baseline"]["id"]))
                )
            )
            .mappings()
            .one()
        )
        baseline_clone = {
            key: value
            for key, value in baseline_row.items()
            if key not in {"id", "created_at", "created_txid"}
        }
        baseline_clone.update(id=uuid4(), project_id=UUID(other["id"]))
        with pytest.raises(IntegrityError):
            await db.execute(models[0].insert().values(**baseline_clone))
        await db.rollback()
        different_concept = await saved_concept(client, state["project"]["id"])
        baseline_clone.update(
            id=uuid4(),
            project_id=UUID(state["project"]["id"]),
            ordinal=2,
            model_version_id=UUID(different_concept["id"]),
        )
        with pytest.raises(IntegrityError):
            await db.execute(models[0].insert().values(**baseline_clone))
        await db.rollback()
    assert (await write(client, "DELETE", base(state["project"]) + "/")).status_code == 204
    async with session_factory() as db:
        for table in models:
            assert await db.scalar(select(func.count()).select_from(table)) == 0
        assert await db.scalar(select(func.count()).select_from(AuditEvent)) > 0
