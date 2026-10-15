import hashlib
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record
from app.design.service import find_version, read_concept
from app.projects.models import Project
from app.scheduling.calculator import calculate, content_hash
from app.scheduling.csv_io import parse_graph
from app.scheduling.models import (
    Activity,
    ActivityVersion,
    CalendarVersion,
    Dependency,
    ScheduleLine,
    ScheduleRun,
)
from app.scheduling.schemas import (
    ActivityRead,
    CalendarRead,
    EdgeRead,
    GraphRead,
    GraphSummary,
    ScheduleRead,
)


async def locked_project(db: AsyncSession, project_id: UUID):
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
        raise HTTPException(404, "Scheduling version not found")
    return row


async def read_graph(db, version):
    activities = (
        await db.scalars(
            select(Activity).where(Activity.version_id == version.id).order_by(Activity.key)
        )
    ).all()
    keys = {a.id: a.key for a in activities}
    dependencies = (
        await db.scalars(select(Dependency).where(Dependency.version_id == version.id))
    ).all()
    return GraphRead(
        **GraphSummary.model_validate(version).model_dump(),
        activities=[ActivityRead.model_validate(a) for a in activities],
        dependencies=sorted(
            [
                EdgeRead(
                    predecessor=keys[d.predecessor_id],
                    successor=keys[d.successor_id],
                    source_row=d.source_row,
                )
                for d in dependencies
            ],
            key=lambda e: (e.predecessor, e.successor),
        ),
    )


async def import_graph(db, auth, project_id, payload, activities_raw, dependencies_raw):
    nodes, edges = parse_graph(activities_raw, dependencies_raw)
    await locked_project(db, project_id)
    version = ActivityVersion(
        id=uuid4(),
        project_id=project_id,
        ordinal=await next_ordinal(db, ActivityVersion, project_id),
        **payload.model_dump(),
        activities_hash=hashlib.sha256(activities_raw).hexdigest(),
        dependencies_hash=hashlib.sha256(dependencies_raw).hexdigest(),
        original_activities=activities_raw.decode("utf-8"),
        original_dependencies=dependencies_raw.decode("utf-8"),
    )
    db.add(version)
    await db.flush()
    ids = {}
    for node in nodes:
        activity = Activity(id=uuid4(), version_id=version.id, **node)
        ids[activity.key] = activity.id
        db.add(activity)
    await db.flush()
    for edge in edges:
        db.add(
            Dependency(
                version_id=version.id,
                predecessor_id=ids[edge["predecessor"]],
                successor_id=ids[edge["successor"]],
                source_row=edge["source_row"],
                original_row=edge["original_row"],
            )
        )
    record(
        db,
        auth,
        "activity_graph.imported",
        version.id,
        project_id,
        {
            "ordinal": version.ordinal,
            "activities_hash": version.activities_hash,
            "dependencies_hash": version.dependencies_hash,
            "activities": len(nodes),
            "dependencies": len(edges),
        },
    )
    await db.commit()
    return await read_graph(db, version)


def read_calendar(version):
    return CalendarRead(
        **version.settings,
        **{
            k: getattr(version, k)
            for k in ["id", "project_id", "ordinal", "name", "created_at", "content_hash"]
        },
    )


async def create_calendar(db, auth, project_id, payload):
    await locked_project(db, project_id)
    settings = payload.model_dump(mode="json", exclude={"name"})
    version = CalendarVersion(
        id=uuid4(),
        project_id=project_id,
        ordinal=await next_ordinal(db, CalendarVersion, project_id),
        name=payload.name,
        settings=settings,
        content_hash=content_hash(settings),
    )
    db.add(version)
    record(
        db,
        auth,
        "calendar.created",
        version.id,
        project_id,
        {"ordinal": version.ordinal, "content_hash": version.content_hash},
    )
    await db.commit()
    return read_calendar(version)


async def create_run(db, auth, project_id, payload):
    await locked_project(db, project_id)
    graph = await read_graph(
        db, await find(db, ActivityVersion, project_id, payload.activity_version_id)
    )
    calendar = read_calendar(await find(db, CalendarVersion, project_id, payload.calendar_id))
    concept = (
        await read_concept(db, await find_version(db, project_id, payload.model_version_id))
        if payload.model_version_id
        else None
    )
    result = calculate(graph, calendar, payload, concept)
    version = ScheduleRun(
        id=uuid4(),
        project_id=project_id,
        ordinal=await next_ordinal(db, ScheduleRun, project_id),
        name=payload.name,
        activity_version_id=graph.id,
        calendar_id=calendar.id,
        snapshot_id=result.snapshot_id,
        engine_version=result.engine_version,
        content_hash=result.content_hash,
        result=result.model_dump(mode="json", exclude={"lines"}),
    )
    db.add(version)
    await db.flush()
    for line in result.lines:
        db.add(
            ScheduleLine(
                run_id=version.id,
                activity_id=line.activity_id,
                quantity_id=line.quantity_id,
                result=line.model_dump(mode="json"),
            )
        )
    record(
        db,
        auth,
        "schedule.calculated",
        version.id,
        project_id,
        {
            "ordinal": version.ordinal,
            "content_hash": version.content_hash,
            "engine_version": version.engine_version,
            "status": result.status,
        },
    )
    await db.commit()
    return await read_run(db, version)


async def read_run(db, version):
    lines = (await db.scalars(select(ScheduleLine).where(ScheduleLine.run_id == version.id))).all()
    return ScheduleRead(
        **version.result,
        lines=sorted(
            [line.result for line in lines],
            key=lambda line: line["key"],
        ),
        **{k: getattr(version, k) for k in ["id", "project_id", "ordinal", "name", "created_at"]},
    )
