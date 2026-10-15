import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from starlette.responses import Response

from app.accounts.security import Auth
from app.core.db import DB
from app.design.models import DesignSnapshot
from app.estimating.csv_io import HEADERS, MAX_CSV_BYTES, csv_text
from app.estimating.models import EstimateVersion, RateLibrary
from app.estimating.schemas import (
    EstimateInput,
    EstimateList,
    EstimateRead,
    LibraryInput,
    LibraryList,
    LibraryRead,
)
from app.estimating.service import (
    create_estimate,
    find_estimate,
    find_library,
    import_library,
    read_estimate,
    read_library,
)
from app.models.models import ModelVersion
from app.projects.access import project_access

router = APIRouter(prefix="/projects/{project_id}", tags=["estimating"])


def attachment(content: str, filename: str, media_type: str = "text/csv") -> Response:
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
    "/rate-libraries/template/",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def rate_template(project_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return attachment(csv_text([HEADERS]), "rate-template.csv")


@router.post("/rate-libraries/import/", response_model=LibraryRead, status_code=201)
async def upload_rates(
    project_id: UUID,
    auth: Auth,
    db: DB,
    file: Annotated[UploadFile, File(description="UTF-8 CSV template; maximum 1 MiB and 500 rows")],
    metadata: Annotated[
        str,
        Form(
            description="JSON object: name, source, region, currency, effective_date (YYYY-MM-DD), all required"
        ),
    ],
):
    await project_access(db, auth, project_id, "write")
    try:
        payload = LibraryInput.model_validate_json(metadata)
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, e["loc"])) for e in exc.errors())
        raise HTTPException(422, f"Invalid library metadata: {fields}") from exc
    if file.content_type not in {
        "text/csv",
        "application/csv",
        "text/plain",
        "application/vnd.ms-excel",
    }:
        raise HTTPException(415, "Upload a UTF-8 rate CSV")
    try:
        raw = await file.read(MAX_CSV_BYTES + 1)
    finally:
        await file.close()
    return await import_library(db, auth, project_id, payload, raw)


@router.get("/rate-libraries/", response_model=LibraryList)
async def libraries(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await project_access(db, auth, project_id)
    query = select(RateLibrary).where(RateLibrary.project_id == project_id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    items = (
        await db.scalars(query.order_by(RateLibrary.ordinal.desc()).offset(offset).limit(limit))
    ).all()
    return LibraryList(items=items, total=total, offset=offset, limit=limit)


@router.get("/rate-libraries/{library_id}/", response_model=LibraryRead)
async def library(project_id: UUID, library_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await read_library(db, await find_library(db, project_id, library_id))


@router.get(
    "/rate-libraries/{library_id}/source/",
    response_class=Response,
    responses={200: {"content": {"text/plain": {"schema": {"type": "string"}}}}},
)
async def library_source(project_id: UUID, library_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    rate_library = await find_library(db, project_id, library_id)
    # Raw untrusted CSV is downloaded as plain text, not opened as a spreadsheet.
    return attachment(rate_library.original_csv, f"rate-source-{library_id}.txt", "text/plain")


@router.post("/estimates/", response_model=EstimateRead, status_code=201)
async def save_estimate(project_id: UUID, payload: EstimateInput, auth: Auth, db: DB):
    await project_access(db, auth, project_id, "write")
    return await create_estimate(db, auth, project_id, payload)


@router.get("/estimates/", response_model=EstimateList)
async def estimates(
    project_id: UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    source_type: Literal["concept", "ifc"] | None = Query(None),
):
    await project_access(db, auth, project_id)
    query = select(EstimateVersion).where(EstimateVersion.project_id == project_id)
    if source_type is not None:
        query = (
            query.join(DesignSnapshot)
            .join(ModelVersion)
            .where(ModelVersion.source_type == source_type)
        )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    items = (
        await db.scalars(query.order_by(EstimateVersion.ordinal.desc()).offset(offset).limit(limit))
    ).all()
    return EstimateList(items=items, total=total, offset=offset, limit=limit)


@router.get("/estimates/{estimate_id}/", response_model=EstimateRead)
async def estimate(project_id: UUID, estimate_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    return await read_estimate(db, await find_estimate(db, project_id, estimate_id))


@router.get(
    "/estimates/{estimate_id}/export/",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def export_estimate(project_id: UUID, estimate_id: UUID, auth: Auth, db: DB):
    await project_access(db, auth, project_id)
    result = await read_estimate(db, await find_estimate(db, project_id, estimate_id))
    # Self-contained BOQ: provenance, scope/coverage, settings, lines and separate additions.
    rows = [["record", "field", "value"]]
    for key in [
        "id",
        "project_id",
        "ordinal",
        "name",
        "created_at",
        "model_version_id",
        "snapshot_id",
        "design_content_hash",
        "design_engine_version",
        "rate_library_id",
        "rate_source_hash",
        "rate_source",
        "rate_region",
        "rate_effective_date",
        "currency",
        "minor_units",
        "currency_rules_version",
        "is_demo_data",
        "calculation_rules_version",
        "content_hash",
        "direct_subtotal",
        "priced_subtotal",
    ]:
        rows.append(["metadata", key, getattr(result, key)])
    for key, value in result.coverage.model_dump().items():
        rows.append(["coverage", key, value])
    for key in ["warnings", "assumptions", "exclusions"]:
        for value in getattr(result, key):
            rows.append([key, "", value])
    rows.append(
        [
            "settings_snapshot",
            "json",
            json.dumps(result.settings_snapshot.model_dump(mode="json"), sort_keys=True),
        ]
    )
    fields = list(type(result.lines[0]).model_fields)
    rows.append(["line", *fields])
    for line in result.lines:
        data = line.model_dump(mode="json")
        rows.append(
            [
                "line",
                *[
                    json.dumps(data[key], sort_keys=True)
                    if isinstance(data[key], (dict, list))
                    else data[key]
                    for key in fields
                ],
            ]
        )
    rows.append(["addition", "kind", "percent", "basis", "unrounded_amount", "amount"])
    for addition in result.additions:
        rows.append(["addition", *addition.model_dump().values()])
    return attachment(csv_text(rows), f"boq-{estimate_id}.csv")
