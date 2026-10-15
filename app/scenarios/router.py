from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.accounts.security import Auth
from app.core.db import DB
from app.projects.access import project_access
from app.scenarios.models import Baseline, ScenarioRun
from app.scenarios.schemas import (
    BaselineInput,
    BaselineList,
    BaselineRead,
    ScenarioInput,
    ScenarioList,
    ScenarioRead,
)
from app.scenarios.service import (
    create_baseline,
    create_scenario,
    find,
    read_baseline,
    read_scenario,
)

router = APIRouter(prefix="/projects/{project_id}", tags=["scenarios"])


async def page(db, model, project_id, offset, limit):
    query = select(model).where(model.project_id == project_id)
    return dict(
        items=(
            await db.scalars(query.order_by(model.ordinal.desc()).offset(offset).limit(limit))
        ).all(),
        total=await db.scalar(select(func.count()).select_from(query.subquery())),
        offset=offset,
        limit=limit,
    )


@router.post("/baselines/", response_model=BaselineRead, status_code=201)
async def save_baseline(project_id: UUID, payload: BaselineInput, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    return await create_baseline(db, auth, project_id, payload)


@router.get("/baselines/", response_model=BaselineList)
async def baselines(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    return await page(db, Baseline, project_id, offset, limit)


@router.get("/baselines/{baseline_id}/", response_model=BaselineRead)
async def baseline(project_id: UUID, baseline_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return read_baseline(await find(db, Baseline, project_id, baseline_id))


@router.post("/scenarios/", response_model=ScenarioRead, status_code=201)
async def save_scenario(project_id: UUID, payload: ScenarioInput, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    return await create_scenario(db, auth, project_id, payload)


@router.get("/scenarios/", response_model=ScenarioList)
async def scenarios(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    return await page(db, ScenarioRun, project_id, offset, limit)


@router.get("/scenarios/{scenario_id}/", response_model=ScenarioRead)
async def scenario(project_id: UUID, scenario_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return read_scenario(await find(db, ScenarioRun, project_id, scenario_id))
