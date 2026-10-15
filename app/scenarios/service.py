from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select

from app.audit.service import record
from app.design.service import find_version, read_concept
from app.estimating.service import find_estimate, find_library, read_estimate, read_library
from app.projects.models import Project
from app.scenarios.calculator import ENGINE, calculate, verify_engines
from app.scenarios.models import Baseline, ScenarioRun
from app.scenarios.schemas import BaselineRead, ScenarioRead
from app.scheduling.calculator import content_hash
from app.scheduling.models import ActivityVersion, ScheduleRun
from app.scheduling.service import find as find_schedule
from app.scheduling.service import read_graph, read_run


async def locked_project(db, project_id):
    project = await db.scalar(
        select(Project)
        .where(Project.id == project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


async def next_ordinal(db, model, project_id):
    return (
        await db.scalar(select(func.max(model.ordinal)).where(model.project_id == project_id)) or 0
    ) + 1


async def find(db, model, project_id, object_id):
    row = await db.scalar(
        select(model).where(model.id == object_id, model.project_id == project_id)
    )
    if row is None:
        raise HTTPException(404, "Scenario or baseline not found")
    return row


def read_baseline(row):
    return BaselineRead(
        **row.result,
        **{
            key: getattr(row, key)
            for key in [
                "id",
                "project_id",
                "ordinal",
                "name",
                "created_at",
                "model_version_id",
                "estimate_id",
                "schedule_run_id",
                "content_hash",
                "engine_version",
            ]
        },
    )


def read_scenario(row):
    return ScenarioRead(
        **row.result,
        **{
            key: getattr(row, key)
            for key in ["id", "project_id", "ordinal", "name", "created_at", "baseline_id"]
        },
    )


async def create_baseline(db, auth, project_id, payload):
    project = await locked_project(db, project_id)
    concept = await read_concept(db, await find_version(db, project_id, payload.model_version_id))
    estimate = await read_estimate(db, await find_estimate(db, project_id, payload.estimate_id))
    schedule = await read_run(
        db, await find_schedule(db, ScheduleRun, project_id, payload.schedule_run_id)
    )
    if estimate.model_version_id != concept.id or estimate.snapshot_id != concept.snapshot.id:
        raise HTTPException(422, "Baseline estimate must use the selected model snapshot")
    if schedule.model_version_id is not None and (
        schedule.model_version_id != concept.id or schedule.snapshot_id != concept.snapshot.id
    ):
        raise HTTPException(
            422,
            "Baseline schedule must use the selected model snapshot or fixed durations without a model",
        )
    library = await read_library(db, await find_library(db, project_id, estimate.rate_library_id))
    graph = await read_graph(
        db, await find_schedule(db, ActivityVersion, project_id, schedule.activity_version_id)
    )
    context = {
        key: getattr(project, key)
        for key in [
            "name",
            "currency",
            "region",
            "timezone",
            "unit_preferences",
            "status",
            "calendar",
        ]
    }
    row = Baseline(
        id=uuid4(),
        project_id=project_id,
        ordinal=await next_ordinal(db, Baseline, project_id),
        name=payload.name,
        model_version_id=concept.id,
        estimate_id=estimate.id,
        schedule_run_id=schedule.id,
        engine_version=ENGINE,
        content_hash="",
        result={
            "concept": concept.model_dump(mode="json"),
            "estimate": estimate.model_dump(mode="json"),
            "schedule": schedule.model_dump(mode="json"),
            "library": library.model_dump(mode="json"),
            "graph": graph.model_dump(mode="json"),
            "project_context": context,
        },
    )
    row.content_hash = content_hash({"engine_version": ENGINE, **row.result})
    db.add(row)
    await db.flush()
    baseline = read_baseline(row)
    verify_engines(baseline)
    record(
        db,
        auth,
        "baseline.created",
        row.id,
        project_id,
        {
            "ordinal": row.ordinal,
            "content_hash": row.content_hash,
            "model_version_id": str(concept.id),
            "estimate_id": str(estimate.id),
            "schedule_run_id": str(schedule.id),
            "engine_version": ENGINE,
        },
    )
    await db.commit()
    return baseline


async def create_scenario(db, auth, project_id, payload):
    await locked_project(db, project_id)
    baseline = read_baseline(await find(db, Baseline, project_id, payload.baseline_id))
    result = calculate(baseline, payload)
    row = ScenarioRun(
        id=uuid4(),
        project_id=project_id,
        ordinal=await next_ordinal(db, ScenarioRun, project_id),
        name=payload.name,
        baseline_id=baseline.id,
        engine_version=result.engine_version,
        content_hash=result.content_hash,
        result=result.model_dump(mode="json"),
    )
    db.add(row)
    await db.flush()
    saved = read_scenario(row)
    record(
        db,
        auth,
        "scenario.created",
        row.id,
        project_id,
        {
            "ordinal": row.ordinal,
            "baseline_id": str(baseline.id),
            "content_hash": row.content_hash,
            "engine_version": result.engine_version,
            "report_version": result.report_version,
            "operations": [change.operation for change in result.changes],
            "status": result.status,
        },
    )
    await db.commit()
    return saved
