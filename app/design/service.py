from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.security import Principal
from app.audit.service import record
from app.design.generator import generate
from app.design.models import DesignSnapshot, Element
from app.design.schemas import ConceptInput, ConceptRead, ElementRead, SnapshotRead
from app.models.models import ModelVersion
from app.projects.models import Project
from app.quantities.calculator import decimal_string
from app.quantities.models import Quantity
from app.quantities.schemas import QuantityRead


async def find_version(db: AsyncSession, project_id: UUID, version_id: UUID) -> ModelVersion:
    version = await db.scalar(
        select(ModelVersion).where(
            ModelVersion.id == version_id, ModelVersion.project_id == project_id
        )
    )
    if version is None:
        raise HTTPException(404, "Model version not found")
    return version


async def create_concept(
    db: AsyncSession, auth: Principal, project_id: UUID, payload: ConceptInput
) -> ConceptRead:
    # Serialize ordinal allocation and project deletion against the project row.
    if await db.scalar(select(Project).where(Project.id == project_id).with_for_update()) is None:
        raise HTTPException(404, "Project not found")
    if payload.parent_version_id is not None:
        parent = await find_version(db, project_id, payload.parent_version_id)
        if parent.source_type != "concept":
            raise HTTPException(422, "unsupported: concept revisions require a concept parent")
    preview = generate(payload)
    ordinal = (
        await db.scalar(
            select(func.max(ModelVersion.ordinal)).where(ModelVersion.project_id == project_id)
        )
        or 0
    ) + 1
    version = ModelVersion(
        id=uuid4(),
        project_id=project_id,
        name=payload.name,
        ordinal=ordinal,
        parent_version_id=payload.parent_version_id,
        source_type="concept",
        design_status="conceptual",
    )
    db.add(version)
    await db.flush()
    snapshot = DesignSnapshot(
        id=uuid4(),
        model_version_id=version.id,
        original_input=payload.model_dump(mode="json"),
        **{
            key: getattr(preview, key)
            for key in [
                "coordinate_system",
                "canonical_unit_system",
                "engine_version",
                "content_hash",
                "assumptions",
                "exclusions",
            ]
        },
        parameters=preview.parameters.model_dump(),
    )
    db.add(snapshot)
    await db.flush()
    elements = {}
    for item in preview.elements:
        element = Element(
            id=uuid4(),
            snapshot_id=snapshot.id,
            **item.model_dump(exclude={"id", "geometry"}),
            geometry=item.geometry.model_dump(mode="json"),
        )
        db.add(element)
        elements[item.key] = element
    await db.flush()
    for item in preview.quantities:
        db.add(
            Quantity(
                id=uuid4(),
                element_id=elements[item.element_key].id,
                **item.model_dump(exclude={"id", "element_id", "element_key", "value"}),
                value=Decimal(item.value) if item.value is not None else None,
            )
        )
    record(
        db,
        auth,
        "concept.created",
        version.id,
        project_id,
        details={
            "snapshot_id": str(snapshot.id),
            "ordinal": ordinal,
            "parent_version_id": str(payload.parent_version_id)
            if payload.parent_version_id
            else None,
            "engine_version": preview.engine_version,
            "content_hash": preview.content_hash,
        },
    )
    await db.commit()
    return await read_concept(db, version)


async def read_concept(db: AsyncSession, version: ModelVersion) -> ConceptRead:
    if version.source_type != "concept":
        raise HTTPException(422, "unsupported: use the IFC model workflow for imported snapshots")
    snapshot = await db.scalar(
        select(DesignSnapshot).where(DesignSnapshot.model_version_id == version.id)
    )
    elements = (
        await db.scalars(
            select(Element).where(Element.snapshot_id == snapshot.id).order_by(Element.key)
        )
    ).all()
    quantities = (
        await db.scalars(
            select(Quantity)
            .join(Element)
            .where(Element.snapshot_id == snapshot.id)
            .order_by(Quantity.kind)
        )
    ).all()
    keys = {e.id: e.key for e in elements}
    return ConceptRead.model_validate(
        {
            **{key: getattr(version, key) for key in ConceptRead.model_fields if key != "snapshot"},
            "snapshot": SnapshotRead(
                id=snapshot.id,
                model_version_id=version.id,
                original_input=snapshot.original_input,
                design_status=version.design_status,
                **{
                    key: getattr(snapshot, key)
                    for key in [
                        "parameters",
                        "coordinate_system",
                        "canonical_unit_system",
                        "engine_version",
                        "content_hash",
                        "assumptions",
                        "exclusions",
                    ]
                },
                elements=[
                    ElementRead(**{key: getattr(e, key) for key in ElementRead.model_fields})
                    for e in elements
                ],
                quantities=[
                    QuantityRead(
                        **{
                            key: getattr(q, key)
                            for key in QuantityRead.model_fields
                            if key not in {"value", "element_key"}
                        },
                        element_key=keys[q.element_id],
                        value=decimal_string(q.value) if q.value is not None else None,
                    )
                    for q in quantities
                ],
            ),
        }
    )
