"""Project-scoped, non-persisting local research. No provider or domain writes."""

from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.accounts.security import Auth
from app.core.db import DB
from app.predictions.engine import evaluate
from app.predictions.schemas import ResearchInput, ResearchReport
from app.projects.access import project_access

router = APIRouter(
    prefix="/projects/{project_id}/predictive-research", tags=["Predictive research"]
)


@router.post("/evaluate/", response_model=ResearchReport)
async def evaluate_research(project_id: UUID, payload: ResearchInput, auth: Auth, db: DB):
    project, _ = await project_access(db, auth, project_id, "write")
    if payload.dataset.currency != project.currency:
        raise HTTPException(
            422, "Research currency must match the selected project; conversion is unsupported"
        )
    if payload.dataset.hours_per_working_day != project.calendar["hours_per_day"]:
        raise HTTPException(
            422, "Normalize historical working-day hours to the selected project calendar"
        )
    return evaluate(payload)
