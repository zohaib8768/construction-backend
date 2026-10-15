import asyncio
import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.db import session_factory
from app.scheduling.calculator import calculate, content_hash
from app.scheduling.csv_io import MAX_BYTES, parse_graph
from app.scheduling.models import (
    Activity,
    ActivityVersion,
    CalendarVersion,
    Dependency,
    ScheduleLine,
    ScheduleRun,
)
from app.scheduling.schemas import CalendarInput, CalendarRead, GraphRead, ScheduleInput
from tests.conftest import PROJECT, create_project, new_client, register, write
from tests.test_concept import FIXTURE_ROOT, concept_input, saved_concept

ACTIVITIES = (FIXTURE_ROOT / "activities.csv").read_bytes()
DEPENDENCIES = (FIXTURE_ROOT / "dependencies.csv").read_bytes()
GOLDEN = json.loads((FIXTURE_ROOT / "schedule-baseline.json").read_text())
CALENDAR = dict(
    name="Explicit weekdays",
    working_weekdays=[0, 1, 2, 3, 4],
    hours_per_day=8,
    holidays=[],
    timezone="Asia/Karachi",
)


def pure_inputs(raw=ACTIVITIES, dependencies=DEPENDENCIES, **calendar_changes):
    nodes, edges = parse_graph(raw, dependencies)
    graph = GraphRead(
        id=uuid4(),
        project_id=uuid4(),
        ordinal=1,
        name="Synthetic graph",
        source="fixtures",
        is_demo_data=True,
        created_at=datetime.now(UTC),
        activities_hash=hashlib.sha256(raw).hexdigest(),
        dependencies_hash=hashlib.sha256(dependencies).hexdigest(),
        activities=[dict(id=uuid4(), **n) for n in nodes],
        dependencies=edges,
    )
    calendar = CalendarRead(
        **(CALENDAR | calendar_changes),
        id=uuid4(),
        project_id=graph.project_id,
        ordinal=1,
        created_at=datetime.now(UTC),
        content_hash="fixture",
    )
    payload = ScheduleInput(
        name="Synthetic schedule",
        activity_version_id=graph.id,
        calendar_id=calendar.id,
        start_date=GOLDEN["start_date"],
        duration_mappings=[],
    )
    return graph, calendar, payload


@pytest.mark.parametrize(
    "c,duration,critical,float_c",
    [
        (2, 10, ["A", "B", "D"], 3),
        (4, 10, ["A", "B", "D"], 1),
        (5, 10, ["A", "B", "C", "D"], 0),
        (6, 11, ["A", "C", "D"], 0),
    ],
)
def test_cpm_reference_float_and_parallel_paths(c, duration, critical, float_c):
    graph, calendar, payload = pure_inputs(
        ACTIVITIES.replace(b"Procurement,2", f"Procurement,{c}".encode())
    )
    result = calculate(graph, calendar, payload)
    assert result.project_duration_workdays == duration
    assert sorted(result.critical_activities) == critical
    line = next(line for line in result.lines if line.key == "C")
    assert line.total_float == float_c
    assert line.earliest_start == 3 and line.latest_start == 3 + float_c
    assert result.project_duration_workdays != sum(line.duration_workdays for line in result.lines)
    if c == 2:
        assert result.project_finish_date.isoformat() == GOLDEN["baseline"]["finish_date"]
    if c == 6:
        assert result.project_finish_date.isoformat() == GOLDEN["C_duration_6"]["finish_date"]


def test_weekend_holiday_alignment_and_calendar_hours():
    graph, calendar, payload = pure_inputs(holidays=["2026-10-19"])
    result = calculate(graph, calendar, payload)
    assert result.project_finish_date.isoformat() == GOLDEN["holiday_2026_10_19"]["finish_date"]
    assert (
        next(line for line in result.lines if line.key == "B").start_date.isoformat()
        == "2026-10-22"
    )
    weekend = payload.model_copy(update={"start_date": payload.start_date.replace(day=17)})
    assert calculate(graph, calendar, weekend).effective_start_date.isoformat() == "2026-10-20"
    assert (
        calculate(
            graph, calendar.model_copy(update={"hours_per_day": 4}), payload
        ).project_duration_workdays
        == 10
    )


def test_independent_tasks_and_zero_duration_milestones():
    graph, calendar, payload = pure_inputs(
        b"activity_id,name,duration_workdays\nA,Long,3\nB,Independent,2\nC,Milestone,0\n",
        b"predecessor,successor,relationship,lag_workdays\nA,C,FS,0\n",
    )
    result = calculate(graph, calendar, payload)
    assert result.project_duration_workdays == 3
    assert next(line for line in result.lines if line.key == "B").total_float == 1
    milestone = next(line for line in result.lines if line.key == "C")
    assert milestone.earliest_start == milestone.earliest_finish == 3
    assert milestone.start_date == milestone.finish_date
    assert result.project_finish_date == milestone.finish_date


def test_missing_duration_and_deterministic_hash():
    graph, calendar, payload = pure_inputs(ACTIVITIES.replace(b"Procurement,2", b"Procurement,"))
    result = calculate(graph, calendar, payload)
    assert result.status == "incomplete" and result.project_duration_workdays is None
    assert result.project_finish_date is None and all(
        line.earliest_start is None and line.critical is None for line in result.lines
    )
    assert next(line for line in result.lines if line.key == "B").duration_workdays == 5
    assert (
        calculate(
            graph, calendar, payload.model_copy(update={"name": "Different display name"})
        ).content_hash
        == result.content_hash
    )
    assert (
        calculate(
            graph,
            calendar,
            payload.model_copy(update={"start_date": payload.start_date.replace(day=20)}),
        ).content_hash
        != result.content_hash
    )


@pytest.mark.parametrize(
    "raw,deps",
    [
        (ACTIVITIES, DEPENDENCIES + b"D,A,FS,0\n"),
        (ACTIVITIES, DEPENDENCIES.replace(b"FS,0", b"SS,0")),
        (ACTIVITIES, DEPENDENCIES.replace(b"FS,0", b"FS,1")),
        (ACTIVITIES, DEPENDENCIES + b"A,A,FS,0\n"),
        (ACTIVITIES, DEPENDENCIES + b"A,X,FS,0\n"),
        (ACTIVITIES, DEPENDENCIES + b"A,B,FS,0\n"),
        (ACTIVITIES + b"a,Duplicate,1\n", DEPENDENCIES),
        (ACTIVITIES.replace(b"Procurement,2", b"Procurement,-1"), DEPENDENCIES),
        (ACTIVITIES.replace(b"Procurement,2", b"Procurement,1.5"), DEPENDENCIES),
        (ACTIVITIES.replace(b"Procurement,2", b"Procurement,10001"), DEPENDENCIES),
        (b"wrong\n", DEPENDENCIES),
        (b"activity_id,name,duration_workdays\n", DEPENDENCIES),
        (ACTIVITIES + b"\xff", DEPENDENCIES),
        (ACTIVITIES.replace(b"Site preparation", b"bad\x00name"), DEPENDENCIES),
        (ACTIVITIES.replace(b"Procurement,2", b'"bad\nname",2'), DEPENDENCIES),
    ],
)
def test_invalid_graphs(raw, deps):
    with pytest.raises(HTTPException) as exc:
        parse_graph(raw, deps)
    assert exc.value.status_code == 422


def test_bounded_imports_and_horizon():
    with pytest.raises(HTTPException) as exc:
        parse_graph(b"x" * (MAX_BYTES + 1), DEPENDENCIES)
    assert exc.value.status_code == 413
    with pytest.raises(HTTPException):
        parse_graph(
            b"activity_id,name,duration_workdays\n"
            + b"".join(f"A{i},Name,1\n".encode() for i in range(501)),
            b"predecessor,successor,relationship,lag_workdays\n",
        )
    graph, calendar, payload = pure_inputs(
        ACTIVITIES.replace(b"preparation,3", b"preparation,10000")
    )
    with pytest.raises(HTTPException, match="10000"):
        calculate(graph, calendar, payload)


@pytest.mark.parametrize(
    "changes",
    [
        dict(working_weekdays=[]),
        dict(working_weekdays=[1, 1]),
        dict(working_weekdays=[7]),
        dict(working_weekdays=[True]),
        dict(hours_per_day=1.5),
        dict(timezone="Mars/Office"),
        dict(holidays=["20261019"]),
        dict(holidays=["2026-10-19", "2026-10-19"]),
    ],
)
def test_explicit_calendar_validation(changes):
    with pytest.raises(ValidationError):
        CalendarInput(**(CALENDAR | changes))


def base(project):
    return f"/api/v1/projects/{project['id']}"


async def upload(client, project, raw=ACTIVITIES, deps=DEPENDENCIES, **metadata):
    return await write(
        client,
        "POST",
        base(project) + "/activities/import/",
        files={
            "activities": ("untrusted.csv", raw, "text/csv"),
            "dependencies": ("edges.csv", deps, "text/csv"),
        },
        data={
            "metadata": json.dumps(
                dict(
                    name="Synthetic fixture",
                    source="fixtures/activities.csv + dependencies.csv",
                    is_demo_data=True,
                )
                | metadata
            )
        },
    )


async def setup(client, raw=ACTIVITIES):
    await register(client)
    project = await create_project(client)
    response = await upload(client, project, raw)
    assert response.status_code == 201, response.text
    response2 = await write(client, "POST", base(project) + "/calendars/", json=CALENDAR)
    assert response2.status_code == 201, response2.text
    return project, response.json(), response2.json()


def run_input(graph, calendar, **changes):
    return (
        dict(
            name="Synthetic benchmark",
            activity_version_id=graph["id"],
            calendar_id=calendar["id"],
            start_date=GOLDEN["start_date"],
            duration_mappings=[],
        )
        | changes
    )


async def save(client, project, payload):
    response = await write(client, "POST", base(project) + "/schedules/calculate/", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def test_persisted_golden_provenance_sources_immutability_and_audit(client):
    project, graph, calendar = await setup(client)
    original = await save(client, project, run_input(graph, calendar))
    assert original["project_duration_workdays"] == GOLDEN["baseline"]["duration_workdays"]
    assert original["critical_activities"] == GOLDEN["baseline"]["critical_activities"]
    assert original["is_demo_data"] is True
    assert original["activities_hash"] == hashlib.sha256(ACTIVITIES).hexdigest()
    for kind, raw in [("activities", ACTIVITIES), ("dependencies", DEPENDENCIES)]:
        response = await client.get(
            base(project) + f"/activity-versions/{graph['id']}/source/{kind}/"
        )
        assert response.content == raw and response.headers["content-type"].startswith("text/plain")
    new_graph = (
        await upload(client, project, ACTIVITIES.replace(b"Procurement,2", b"Procurement,6"))
    ).json()
    changed = await save(client, project, run_input(new_graph, calendar))
    assert changed["project_duration_workdays"] == 11 and changed["critical_activities"] == [
        "A",
        "C",
        "D",
    ]
    response = await write(
        client, "POST", base(project) + "/calendars/", json=CALENDAR | {"holidays": ["2026-10-19"]}
    )
    assert response.json()["ordinal"] == 2
    assert (
        await write(
            client,
            "PUT",
            base(project) + "/",
            json=PROJECT | {"calendar": {"working_weekdays": [0], "hours_per_day": 4}},
        )
    ).status_code == 200
    assert (
        await client.get(base(project) + f"/schedule-runs/{original['id']}/")
    ).json() == original
    second = await save(client, project, run_input(graph, calendar, name="Same semantic inputs"))
    assert second["content_hash"] == original["content_hash"]
    async with session_factory() as db:
        actions = (
            (
                await db.execute(
                    text("SELECT action FROM audit_events WHERE project_id = :id"),
                    {"id": UUID(project["id"])},
                )
            )
            .scalars()
            .all()
        )
        assert {"activity_graph.imported", "calendar.created", "schedule.calculated"} <= set(
            actions
        )
        for table in [
            ActivityVersion,
            Activity,
            Dependency,
            CalendarVersion,
            ScheduleRun,
            ScheduleLine,
        ]:
            row = await db.scalar(select(table).limit(1))
            row_id = row.id
            with pytest.raises(IntegrityError):
                await db.execute(
                    text(f"UPDATE {table.__tablename__} SET id = id WHERE id = :id"), {"id": row_id}
                )
            await db.rollback()
            with pytest.raises(IntegrityError):
                await db.execute(
                    text(f"DELETE FROM {table.__tablename__} WHERE id = :id"), {"id": row_id}
                )
            await db.rollback()
        db.add(
            Activity(
                version_id=UUID(graph["id"]),
                key="Late",
                name="Forbidden",
                duration_workdays=1,
                source_row=99,
                original_row={},
            )
        )
        with pytest.raises(IntegrityError, match="cannot append"):
            await db.flush()
        await db.rollback()
    assert (await write(client, "DELETE", base(project) + "/")).status_code == 204
    async with session_factory() as db:
        for table in [
            ActivityVersion,
            Activity,
            Dependency,
            CalendarVersion,
            ScheduleRun,
            ScheduleLine,
        ]:
            assert await db.scalar(select(func.count()).select_from(table)) == 0
        assert await db.scalar(text("SELECT count(*) FROM audit_events")) > 0


async def test_cycles_atomic_missing_duration_and_productivity(client):
    project, graph, calendar = await setup(
        client, ACTIVITIES.replace(b"Procurement,2", b"Procurement,")
    )
    assert (await upload(client, project, deps=DEPENDENCIES + b"D,A,FS,0\n")).status_code == 422
    assert (await client.get(base(project) + "/activity-versions/")).json()["total"] == 1
    incomplete = await save(client, project, run_input(graph, calendar))
    assert incomplete["status"] == "incomplete" and incomplete["project_finish_date"] is None
    concept = await saved_concept(
        client,
        project["id"],
        concept_input(footprint_width_m="10", footprint_depth_m="10", storeys=1),
    )
    quantity = next(q for q in concept["snapshot"]["quantities"] if q["kind"] == "gross_floor_area")
    activity = next(a for a in graph["activities"] if a["key"] == "C")
    mapping = dict(
        activity_id=activity["id"],
        quantity_id=quantity["id"],
        unit="m2",
        daily_productivity="30",
        reason="Explicit area work scope; synthetic productivity",
    )
    payload = run_input(
        graph, calendar, model_version_id=concept["id"], duration_mappings=[mapping]
    )
    complete = await save(client, project, payload)
    line = next(line for line in complete["lines"] if line["key"] == "C")
    assert line["duration_workdays"] == 4 and complete["project_duration_workdays"] == 10
    assert line["evidence"]["quantity"] == "100" and line["evidence"]["daily_productivity"] == "30"
    assert complete["snapshot_id"] == concept["snapshot"]["id"]
    for bad in [
        dict(unit="m3"),
        dict(daily_productivity="0"),
        dict(daily_productivity="1e2"),
        dict(daily_productivity="0.000001"),
        dict(quantity_id=str(uuid4())),
        dict(activity_id=graph["activities"][0]["id"]),
    ]:
        assert (
            await write(
                client,
                "POST",
                base(project) + "/schedules/calculate/",
                json=payload | {"duration_mappings": [mapping | bad]},
            )
        ).status_code == 422
    assert (
        await write(
            client,
            "POST",
            base(project) + "/schedules/calculate/",
            json=payload | {"duration_mappings": [mapping, mapping]},
        )
    ).status_code == 422
    slab = next(q for q in concept["snapshot"]["quantities"] if q["kind"] == "slab_volume")
    if slab["value"] is not None:
        missing = await saved_concept(client, project["id"], concept_input(slab_thickness_m=None))
        slab = next(q for q in missing["snapshot"]["quantities"] if q["kind"] == "slab_volume")
    else:
        missing = concept
    result = await save(
        client,
        project,
        payload
        | {
            "model_version_id": missing["id"],
            "duration_mappings": [mapping | {"quantity_id": slab["id"], "unit": "m3"}],
        },
    )
    assert result["status"] == "incomplete" and result["project_duration_workdays"] is None


@pytest.mark.parametrize(
    "role,can_write", [("viewer", False), ("reviewer", False), ("editor", True), ("manager", True)]
)
async def test_all_routes_roles_current_membership_and_tenant_scope(client, role, can_write):
    project, graph, calendar = await setup(client)
    run = await save(client, project, run_input(graph, calendar))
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
        "/activities/template/activities/",
        "/activities/template/dependencies/",
        "/activity-versions/",
        f"/activity-versions/{graph['id']}/",
        f"/activity-versions/{graph['id']}/source/activities/",
        f"/activity-versions/{graph['id']}/source/dependencies/",
        "/calendars/",
        f"/calendars/{calendar['id']}/",
        "/schedule-runs/",
        f"/schedule-runs/{run['id']}/",
    ]
    async with new_client() as other:
        assert (
            await other.post(
                "/api/v1/auth/login",
                json={"email": "member@example.com", "password": "member-password-long"},
            )
        ).status_code == 200
        for route in routes:
            assert (await other.get(base(project) + route)).status_code == 200
            assert (await other.get(base(hidden) + route)).status_code == 404
        assert (await upload(other, project)).status_code == (201 if can_write else 403)
        for route, payload in [
            ("/calendars/", CALENDAR),
            ("/schedules/calculate/", run_input(graph, calendar)),
        ]:
            assert (
                await write(other, "POST", base(project) + route, json=payload)
            ).status_code == (201 if can_write else 403)
        assert (
            await write(client, "DELETE", base(project) + f"/members/{member['id']}/")
        ).status_code == 204
        assert (await other.get(base(project) + f"/schedule-runs/{run['id']}/")).status_code == 404
    async with new_client() as stranger:
        await register(stranger, "stranger@example.com")
        for route in routes:
            assert (await stranger.get(base(project) + route)).status_code == 404
        assert (await upload(stranger, project)).status_code == 404
        for route, payload in [
            ("/calendars/", CALENDAR),
            ("/schedules/calculate/", run_input(graph, calendar)),
        ]:
            assert (
                await write(stranger, "POST", base(project) + route, json=payload)
            ).status_code == 404


async def test_cross_project_refs_csrf_and_database_invariants(client):
    project, graph, calendar = await setup(client)
    other = await create_project(client)
    for changes in [
        dict(activity_version_id=str(uuid4())),
        dict(calendar_id=str(uuid4())),
        dict(model_version_id=str(uuid4())),
    ]:
        assert (
            await write(
                client,
                "POST",
                base(project) + "/schedules/calculate/",
                json=run_input(graph, calendar, **changes),
            )
        ).status_code == 404
    assert (
        await write(
            client, "POST", base(other) + "/schedules/calculate/", json=run_input(graph, calendar)
        )
    ).status_code == 404
    assert (await client.post(base(project) + "/calendars/", json=CALENDAR)).status_code == 403
    result = await save(client, project, run_input(graph, calendar))
    async with session_factory() as db:
        original = await db.get(ScheduleRun, UUID(result["id"]))
        data = {
            c.name: getattr(original, c.name)
            for c in ScheduleRun.__table__.columns
            if c.name not in {"id", "created_at", "created_txid"}
        }
        data["project_id"] = UUID(other["id"])
        db.add(ScheduleRun(id=uuid4(), **data))
        with pytest.raises(IntegrityError, match="references must belong"):
            await db.flush()
        await db.rollback()


async def test_concurrent_ordinals_pagination_and_source_bom(client):
    project, graph, calendar = await setup(client)
    imports = await asyncio.gather(
        *(upload(client, project, b"\xef\xbb\xbf" + ACTIVITIES) for _ in range(3))
    )
    assert sorted(r.json()["ordinal"] for r in imports) == [2, 3, 4]
    for response in imports:
        version = response.json()
        assert (
            await client.get(
                base(project) + f"/activity-versions/{version['id']}/source/activities/"
            )
        ).content == b"\xef\xbb\xbf" + ACTIVITIES
    results = await asyncio.gather(
        *(save(client, project, run_input(graph, calendar)) for _ in range(3))
    )
    assert sorted(r["ordinal"] for r in results) == [1, 2, 3]
    for route, total in [("/activity-versions/", 4), ("/calendars/", 1), ("/schedule-runs/", 3)]:
        page = (await client.get(base(project) + route + "?limit=1&offset=0")).json()
        assert page["total"] == total and len(page["items"]) == 1
        assert (await client.get(base(project) + route + "?limit=101")).status_code == 422


async def test_productivity_ceiling_near_integer_and_reference_scope(client):
    from app.design.schemas import ConceptRead

    project, graph_json, calendar_json = await setup(
        client, ACTIVITIES.replace(b"Procurement,2", b"Procurement,")
    )
    concept_json = await saved_concept(client, project["id"])
    concept = ConceptRead.model_validate(concept_json)
    quantity = next(q for q in concept.snapshot.quantities if q.kind == "gross_floor_area")
    activity = next(a for a in graph_json["activities"] if a["key"] == "C")
    mapping = dict(
        activity_id=activity["id"],
        quantity_id=str(quantity.id),
        unit="m2",
        daily_productivity="1",
        reason="Synthetic exact-ceiling boundary",
    )
    payload = ScheduleInput(
        **run_input(
            graph_json,
            calendar_json,
            model_version_id=concept_json["id"],
            duration_mappings=[mapping],
        )
    )
    graph = GraphRead.model_validate(graph_json)
    calendar = CalendarRead.model_validate(calendar_json)
    # This is indistinguishable from 100 as float; exact arithmetic must yield 101.
    quantity.value = "100.000000000000000001"
    assert (
        next(
            line for line in calculate(graph, calendar, payload, concept).lines if line.key == "C"
        ).duration_workdays
        == 101
    )
    quantity.value = "0"
    assert (
        next(
            line for line in calculate(graph, calendar, payload, concept).lines if line.key == "C"
        ).duration_workdays
        == 0
    )
    foreign = await create_project(client)
    foreign_concept = await saved_concept(client, foreign["id"])
    foreign_q = foreign_concept["snapshot"]["quantities"][0]["id"]
    response = await write(
        client,
        "POST",
        base(project) + "/schedules/calculate/",
        json=payload.model_dump(mode="json")
        | {"duration_mappings": [mapping | {"quantity_id": foreign_q}]},
    )
    assert response.status_code == 422


async def test_upload_metadata_mime_limits_and_anonymous_routes(client):
    project, graph, calendar = await setup(client)
    run = await save(client, project, run_input(graph, calendar))
    for metadata in [
        dict(source="bad\x00source"),
        dict(is_demo_data="true"),
        dict(name=""),
        dict(extra="unsupported"),
    ]:
        assert (await upload(client, project, **metadata)).status_code == 422
    assert (await upload(client, project, raw=b"x" * (MAX_BYTES + 1))).status_code == 413
    response = await write(
        client,
        "POST",
        base(project) + "/activities/import/",
        files={
            "activities": ("a.csv", ACTIVITIES, "application/octet-stream"),
            "dependencies": ("d.csv", DEPENDENCIES, "text/csv"),
        },
        data={"metadata": json.dumps(dict(name="x", source="x", is_demo_data=False))},
    )
    assert response.status_code == 415
    assert (await client.get(base(project) + "/activity-versions/")).json()["total"] == 1
    async with new_client() as anonymous:
        for suffix in [
            "/activities/template/activities/",
            "/activity-versions/",
            f"/activity-versions/{graph['id']}/source/activities/",
            "/calendars/",
            f"/calendars/{calendar['id']}/",
            "/schedule-runs/",
            f"/schedule-runs/{run['id']}/",
        ]:
            assert (await anonymous.get(base(project) + suffix)).status_code == 401
        assert (await upload(anonymous, project)).status_code == 401


async def test_stored_result_hash_preserves_zero_duration_topology_order(client):
    raw = b"activity_id,name,duration_workdays\nZ,Start,0\nA,Finish,0\n"
    deps = b"predecessor,successor,relationship,lag_workdays\nZ,A,FS,0\n"
    project, _, calendar = await setup(client)
    graph = (await upload(client, project, raw, deps)).json()
    result = await save(client, project, run_input(graph, calendar))
    assert result["project_duration_workdays"] == 0
    assert result["project_finish_date"] == result["effective_start_date"]
    hashed = {
        k: v
        for k, v in result.items()
        if k not in {"id", "project_id", "ordinal", "name", "created_at", "content_hash"}
    }
    hashed["settings_snapshot"].pop("name")
    hashed["calendar_snapshot"].pop("name")
    hashed["calendar_snapshot"].pop("created_at")
    assert content_hash(hashed) == result["content_hash"]
