import hashlib
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.security import Principal
from app.audit.service import record
from app.core.currencies import CURRENCY_VERSION, MINOR_UNITS
from app.design.service import find_version, read_concept
from app.estimating.calculator import calculate
from app.estimating.csv_io import parse_rates
from app.estimating.models import EstimateLine, EstimateVersion, RateItem, RateLibrary
from app.estimating.schemas import (
    EstimateInput,
    EstimateRead,
    LibraryInput,
    LibraryRead,
    LibrarySummary,
    LineRead,
    RateRead,
)
from app.models.ifc_service import read_ifc
from app.projects.models import Project
from app.quantities.calculator import decimal_string


async def locked_project(db: AsyncSession, project_id: UUID) -> Project:
    project = await db.scalar(
        select(Project)
        .where(Project.id == project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


async def next_ordinal(db: AsyncSession, model, project_id: UUID) -> int:
    return (
        await db.scalar(select(func.max(model.ordinal)).where(model.project_id == project_id)) or 0
    ) + 1


async def find_library(db: AsyncSession, project_id: UUID, library_id: UUID) -> RateLibrary:
    library = await db.scalar(
        select(RateLibrary).where(
            RateLibrary.id == library_id, RateLibrary.project_id == project_id
        )
    )
    if library is None:
        raise HTTPException(404, "Rate library not found")
    return library


async def read_library(db: AsyncSession, library: RateLibrary) -> LibraryRead:
    rates = (
        await db.scalars(
            select(RateItem).where(RateItem.library_id == library.id).order_by(RateItem.cost_code)
        )
    ).all()
    return LibraryRead(
        **LibrarySummary.model_validate(library).model_dump(),
        items=[
            RateRead(
                **{key: getattr(rate, key) for key in RateRead.model_fields if key != "unit_rate"},
                unit_rate=decimal_string(rate.unit_rate),
            )
            for rate in rates
        ],
    )


async def import_library(
    db: AsyncSession, auth: Principal, project_id: UUID, metadata: LibraryInput, raw: bytes
) -> LibraryRead:
    _, rows = parse_rates(raw, metadata)
    project = await locked_project(db, project_id)
    if metadata.currency != project.currency:
        raise HTTPException(422, "Library currency must match project currency; no implicit FX")
    library = RateLibrary(
        id=uuid4(),
        project_id=project_id,
        ordinal=await next_ordinal(db, RateLibrary, project_id),
        **metadata.model_dump(),
        currency_rules_version=CURRENCY_VERSION,
        minor_units=MINOR_UNITS[metadata.currency],
        is_demo_data=any(row.is_demo_data for row, _, _ in rows),
        source_hash=hashlib.sha256(raw).hexdigest(),
        # Preserve exact UTF-8 bytes, including BOM, for source hash/download reproduction.
        original_csv=raw.decode("utf-8"),
    )
    db.add(library)
    await db.flush()
    for rate, original, row_number in rows:
        db.add(
            RateItem(
                library_id=library.id,
                unit_rate=Decimal(rate.rate),
                source_row=row_number,
                original_row=original,
                **rate.model_dump(exclude={"currency", "rate"}),
            )
        )
    record(
        db,
        auth,
        "rate_library.imported",
        library.id,
        project_id,
        {
            "source_hash": library.source_hash,
            "ordinal": library.ordinal,
            "rows": len(rows),
            "currency_rules_version": CURRENCY_VERSION,
        },
    )
    await db.commit()
    return await read_library(db, library)


async def create_estimate(
    db: AsyncSession, auth: Principal, project_id: UUID, payload: EstimateInput
) -> EstimateRead:
    project = await locked_project(db, project_id)
    source = await find_version(db, project_id, payload.model_version_id)
    concept = (
        await read_ifc(db, source)
        if source.source_type == "ifc"
        else await read_concept(db, source)
    )
    library = await read_library(db, await find_library(db, project_id, payload.rate_library_id))
    if project.currency != library.currency:
        raise HTTPException(
            422,
            "Selected rate version currency differs from current project currency; import a matching library, no FX",
        )
    result = calculate(concept, library, payload)
    version = EstimateVersion(
        id=uuid4(),
        project_id=project_id,
        snapshot_id=result.snapshot_id,
        rate_library_id=library.id,
        ordinal=await next_ordinal(db, EstimateVersion, project_id),
        name=payload.name,
        calculation_rules_version=result.calculation_rules_version,
        content_hash=result.content_hash,
        result=result.model_dump(mode="json", exclude={"lines"}),
    )
    db.add(version)
    await db.flush()
    for line in result.lines:
        db.add(
            EstimateLine(
                id=uuid4(),
                estimate_id=version.id,
                quantity_id=line.quantity_id,
                element_id=line.element_id,
                rate_item_id=line.rate_item_id,
                amount=Decimal(line.amount) if line.amount is not None else None,
                result=line.model_dump(mode="json", exclude={"id"}),
            )
        )
    record(
        db,
        auth,
        "estimate.created",
        version.id,
        project_id,
        {
            "snapshot_id": str(result.snapshot_id),
            "rate_library_id": str(library.id),
            "ordinal": version.ordinal,
            "content_hash": result.content_hash,
            "calculation_rules_version": result.calculation_rules_version,
        },
    )
    await db.commit()
    return await read_estimate(db, version)


async def find_estimate(db: AsyncSession, project_id: UUID, estimate_id: UUID) -> EstimateVersion:
    version = await db.scalar(
        select(EstimateVersion).where(
            EstimateVersion.id == estimate_id, EstimateVersion.project_id == project_id
        )
    )
    if version is None:
        raise HTTPException(404, "Estimate not found")
    return version


async def read_estimate(db: AsyncSession, version: EstimateVersion) -> EstimateRead:
    rows = (
        await db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == version.id))
    ).all()
    lines = sorted(
        [LineRead(id=row.id, **row.result) for row in rows],
        key=lambda line: (line.kind, str(line.quantity_id)),
    )
    return EstimateRead(
        **version.result,
        lines=lines,
        **{
            key: getattr(version, key)
            for key in ["id", "project_id", "name", "ordinal", "created_at"]
        },
    )
