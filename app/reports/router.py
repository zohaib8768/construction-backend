from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from starlette.responses import Response

from app.accounts.security import Auth
from app.core.db import DB
from app.projects.access import project_access
from app.reports.renderer import render_report
from app.scenarios.models import ScenarioRun
from app.scenarios.service import find, read_scenario

router = APIRouter(prefix="/projects/{project_id}", tags=["reports"])


@router.get(
    "/scenarios/{scenario_id}/report/",
    response_class=Response,
    responses={
        200: {
            "content": {
                "text/html": {"schema": {"type": "string"}},
                "application/json": {"schema": {"type": "object"}},
            }
        }
    },
)
async def report(
    project_id: UUID,
    scenario_id: UUID,
    auth: Auth,
    db: DB,
    format: Literal["html", "json"] = Query("html"),
):
    await project_access(db, auth, project_id)
    scenario = read_scenario(await find(db, ScenarioRun, project_id, scenario_id))
    content, media_type = render_report(scenario, format)
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="scenario-{scenario_id}.{format}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; sandbox",
        },
    )
