import logging
import time
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.accounts.router import router as accounts
from app.agent.router import router as agent
from app.assistant.router import router as assistant
from app.core.config import get_settings
from app.core.health import router as health
from app.core.limits import RequestSizeLimit
from app.core.schemas import ErrorRead
from app.design.router import router as design
from app.estimating.router import router as estimating
from app.models.edit_router import router as ifc_edits
from app.models.ifc_router import router as ifc
from app.models.revision_router import router as revisions
from app.models.router import router as assets
from app.predictions.router import router as predictive_research
from app.projects.router import router as projects
from app.reports.revision_export import router as revision_exports
from app.reports.revision_router import router as revision_reviews
from app.reports.router import router as reports
from app.scenarios.router import router as scenarios
from app.scheduling.router import router as scheduling
from app.sitetwin.registration_router import router as site_registrations
from app.sitetwin.router import router as sitetwin

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logger = logging.getLogger("api")
app = FastAPI(
    title="Construction AI Assistant",
    version="0.10.0",
    description="Local conceptual massing, IFC4 import and revision review, deterministic estimates, schedules and scenarios with a confirmation-bound project agent and grounded assistant. Human review required; no engineering certification.",
    responses={
        status: {"model": ErrorRead}
        for status in [401, 403, 404, 409, 413, 415, 422, 429, 500, 503]
    },
)
for router in (
    accounts,
    agent,
    projects,
    assets,
    design,
    estimating,
    scheduling,
    scenarios,
    reports,
    ifc,
    assistant,
    revisions,
    revision_reviews,
    revision_exports,
    sitetwin,
    site_registrations,
    predictive_research,
    ifc_edits,
):
    app.include_router(router, prefix="/api/v1")
app.include_router(health)
app.add_middleware(RequestSizeLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = str(uuid4())
    started = time.monotonic()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    # Never log credentials, request bodies, filenames or commercial data.
    logger.info(
        "request_id=%s method=%s status=%s duration_ms=%.1f",
        request.state.request_id,
        request.method,
        response.status_code,
        (time.monotonic() - started) * 1000,
    )
    return response


def error_response(request: Request, code: str, message: str, status: int, details=None):
    return JSONResponse(
        {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request.state.request_id,
        },
        status_code=status,
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return error_response(request, f"http_{exc.status_code}", str(exc.detail), exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Pydantic input can contain passwords; expose only field paths and messages.
    details = [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]
    return error_response(request, "validation_error", "Check the submitted fields", 422, details)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    logger.error("request_id=%s unhandled_type=%s", request.state.request_id, type(exc).__name__)
    return error_response(request, "internal_error", "An unexpected error occurred", 500)
