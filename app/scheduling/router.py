from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from starlette.responses import Response

from app.accounts.security import Auth
from app.core.db import DB
from app.projects.access import project_access
from app.scheduling.csv_io import ACTIVITY_HEADERS, DEPENDENCY_HEADERS, MAX_BYTES, template
from app.scheduling.models import ActivityVersion, CalendarVersion, ScheduleRun
from app.scheduling.schemas import (
    CalendarInput,
    CalendarList,
    CalendarRead,
    GraphList,
    GraphRead,
    ImportInput,
    ScheduleInput,
    ScheduleList,
    ScheduleRead,
)
from app.scheduling.service import (
    create_calendar,
    create_run,
    find,
    import_graph,
    read_calendar,
    read_graph,
    read_run,
)

router = APIRouter(prefix="/projects/{project_id}", tags=["scheduling"])


def attachment(content, filename, media_type="text/csv"):
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/activities/template/{kind}/",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def graph_template(
    project_id: UUID, kind: Literal["activities", "dependencies"], auth: Auth, db: DB
):
    await project_access(db, auth, project_id)
    return attachment(
        template(ACTIVITY_HEADERS if kind == "activities" else DEPENDENCY_HEADERS),
        f"{kind}-template.csv",
    )


@router.post("/activities/import/", response_model=GraphRead, status_code=201)
async def upload_graph(
    project_id: UUID,
    auth: Auth,
    db: DB,
    activities: Annotated[
        UploadFile,
        File(description="UTF-8 CSV, 1 MiB / 500 activities; blank duration means unavailable"),
    ],
    dependencies: Annotated[
        UploadFile,
        File(
            description="UTF-8 CSV, 1 MiB / 2000 FS0 dependencies; header-only means independent tasks"
        ),
    ],
    metadata: Annotated[
        str, Form(description="JSON: name, source, is_demo_data (explicit boolean)")
    ],
):
    await project_access(db, auth, project_id, "write")
    try:
        payload = ImportInput.model_validate_json(metadata)
    except ValidationError as exc:
        raise HTTPException(
            422, "Invalid graph metadata: name, source, explicit is_demo_data required"
        ) from exc
    raw = []
    try:
        for file in (activities, dependencies):
            if file.content_type not in {
                "text/csv",
                "application/csv",
                "text/plain",
                "application/vnd.ms-excel",
            }:
                raise HTTPException(415, "Upload UTF-8 CSV files")
            raw.append(await file.read(MAX_BYTES + 1))
    finally:
        await activities.close()
        await dependencies.close()
    return await import_graph(db, auth, project_id, payload, *raw)


async def page(db, model, project_id, offset, limit):
    query = select(model).where(model.project_id == project_id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    items = (
        await db.scalars(query.order_by(model.ordinal.desc()).offset(offset).limit(limit))
    ).all()
    return dict(items=items, total=total, offset=offset, limit=limit)


@router.get("/activity-versions/", response_model=GraphList)
async def graphs(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    return await page(db, ActivityVersion, project_id, offset, limit)


@router.get("/activity-versions/{version_id}/", response_model=GraphRead)
async def graph(project_id: UUID, version_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await read_graph(db, await find(db, ActivityVersion, project_id, version_id))


@router.get(
    "/activity-versions/{version_id}/source/{kind}/",
    response_class=Response,
    responses={200: {"content": {"text/plain": {"schema": {"type": "string"}}}}},
)
async def source(
    project_id: UUID,
    version_id: UUID,
    kind: Literal["activities", "dependencies"],
    auth: Auth,
    db: DB,
):
    await project_access(db, auth, project_id)
    version = await find(db, ActivityVersion, project_id, version_id)
    return attachment(
        getattr(version, f"original_{kind}"), f"{kind}-{version_id}.txt", "text/plain"
    )


@router.post("/calendars/", response_model=CalendarRead, status_code=201)
async def save_calendar(project_id: UUID, payload: CalendarInput, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    return await create_calendar(db, auth, project_id, payload)


@router.get("/calendars/", response_model=CalendarList)
async def calendars(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    data = await page(db, CalendarVersion, project_id, offset, limit)
    data["items"] = [read_calendar(row) for row in data["items"]]
    return data


@router.get("/calendars/{calendar_id}/", response_model=CalendarRead)
async def calendar(project_id: UUID, calendar_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return read_calendar(await find(db, CalendarVersion, project_id, calendar_id))


@router.post("/schedules/calculate/", response_model=ScheduleRead, status_code=201)
async def save_run(project_id: UUID, payload: ScheduleInput, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    return await create_run(db, auth, project_id, payload)


@router.get("/schedule-runs/", response_model=ScheduleList)
async def runs(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    return await page(db, ScheduleRun, project_id, offset, limit)


@router.get("/schedule-runs/{run_id}/", response_model=ScheduleRead)
async def run(project_id: UUID, run_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await read_run(db, await find(db, ScheduleRun, project_id, run_id))
