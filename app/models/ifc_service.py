import hashlib
import json
import math
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import Membership
from app.accounts.security import Principal
from app.audit.models import AuditEvent
from app.audit.service import record
from app.core.config import get_settings
from app.design.models import DesignSnapshot, Element
from app.models.ifc_models import IfcImportJob
from app.models.ifc_schemas import (
    IfcElementRead,
    IfcJobRead,
    IfcModelRead,
    IfcModelSummary,
    IfcQuantityRead,
    IfcSnapshotRead,
    IfcUploadInput,
)
from app.models.ifc_storage import save_ifc, save_viewer
from app.models.models import Asset, ModelVersion
from app.models.storage import asset_path
from app.projects.models import Project, ProjectMembership
from app.quantities.calculator import decimal_string
from app.quantities.models import Quantity

ENGINE_VERSION = "ifc-import/1.0.0"
MAX_ACTIVE_IMPORTS = 20


async def check_import_capacity(db: AsyncSession, project_id: UUID):
    active = await db.scalar(
        select(func.count())
        .select_from(IfcImportJob)
        .where(
            IfcImportJob.project_id == project_id, IfcImportJob.status.in_(("queued", "running"))
        )
    )
    if active >= MAX_ACTIVE_IMPORTS:
        raise HTTPException(
            429,
            "Project has reached its capacity of 20 active IFC imports. Wait for processing before adding or retrying imports.",
        )


async def find_job(db: AsyncSession, project_id: UUID, job_id: UUID) -> IfcImportJob:
    job = await db.scalar(
        select(IfcImportJob).where(IfcImportJob.id == job_id, IfcImportJob.project_id == project_id)
    )
    if not job:
        raise HTTPException(404, "IFC job not found")
    return job


async def read_job(db: AsyncSession, job: IfcImportJob) -> IfcJobRead:
    asset = await db.get(Asset, job.asset_id)
    return IfcJobRead(
        **{
            key: getattr(job, key)
            for key in IfcJobRead.model_fields
            if key not in {"filename", "size", "source_hash", "scan_status"}
        },
        filename=asset.filename,
        size=asset.size,
        source_hash=asset.sha256,
        scan_status=asset.scan_status,
    )


async def create_upload(
    db: AsyncSession,
    auth: Principal,
    project_id: UUID,
    payload: IfcUploadInput,
    upload,
    *,
    parent_version_id: UUID | None = None,
    edit_provenance: dict | None = None,
) -> IfcJobRead:
    key, size, checksum, filename = await save_ifc(upload)
    try:
        if not await db.scalar(select(Project).where(Project.id == project_id).with_for_update()):
            raise HTTPException(404, "Project not found")
        previous = await db.scalar(
            select(IfcImportJob).where(
                IfcImportJob.project_id == project_id,
                IfcImportJob.idempotency_key == payload.idempotency_key,
            )
        )
        if previous:
            asset = await db.get(Asset, previous.asset_id)
            if (
                previous.parent_version_id != parent_version_id
                or previous.edit_provenance != edit_provenance
                or asset.sha256 != checksum
                or any(
                    getattr(previous, field) != getattr(payload, field)
                    for field in ("name", "source", "is_demo_data")
                )
            ):
                raise HTTPException(
                    409, "Idempotency key already represents a different IFC upload"
                )
            result = await read_job(db, previous)
            await db.rollback()
            asset_path(key).unlink(missing_ok=True)
            return result
        await check_import_capacity(db, project_id)
        asset = Asset(
            id=uuid4(),
            project_id=project_id,
            object_key=key,
            filename=filename,
            sha256=checksum,
            size=size,
            content_type="application/x-step",
            scan_status="not_scanned",
        )
        job = IfcImportJob(
            id=uuid4(),
            project_id=project_id,
            organization_id=auth.organization.id,
            requested_by=auth.user.id,
            asset_id=asset.id,
            parent_version_id=parent_version_id,
            edit_provenance=edit_provenance,
            **payload.model_dump(),
            warnings=[
                "Antivirus scanning is unavailable; source is not scanned. Structural validation and isolated parsing do not certify file safety."
            ],
        )
        db.add(asset)
        await db.flush()
        db.add(job)
        await db.flush()
        record(
            db,
            auth,
            "ifc.uploaded",
            job.id,
            project_id,
            {"asset_id": str(asset.id), "source_hash": checksum},
        )
        if edit_provenance is not None:
            record(db, auth, "ifc.edit.created", job.id, project_id, edit_provenance)
        await db.commit()
    except Exception:
        await db.rollback()
        asset_path(key).unlink(missing_ok=True)
        raise
    # PostgreSQL is the durable queue. Broker outage leaves the job queued for scanner recovery.
    from app.models.ifc_tasks import dispatch_job

    await dispatch_job(job.id)
    await db.refresh(job)
    return await read_job(db, job)


async def retry_job(
    db: AsyncSession, auth: Principal, project_id: UUID, job_id: UUID
) -> IfcJobRead:
    await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
    job = await db.scalar(
        select(IfcImportJob)
        .where(IfcImportJob.id == job_id, IfcImportJob.project_id == project_id)
        .with_for_update()
    )
    if not job:
        raise HTTPException(404, "IFC job not found")
    if job.status != "failed" or job.attempt >= 3:
        raise HTTPException(
            409, "Only failed IFC jobs with fewer than three attempts can be retried"
        )
    await check_import_capacity(db, project_id)
    job.status, job.attempt = "queued", job.attempt + 1
    job.requested_by, job.organization_id = auth.user.id, auth.organization.id
    job.claim_token = job.started_at = job.finished_at = job.dispatched_at = None
    job.error_code = job.error_message = None
    record(db, auth, "ifc.retried", job.id, project_id, {"attempt": job.attempt})
    await db.commit()
    from app.models.ifc_tasks import dispatch_job

    await dispatch_job(job.id)
    await db.refresh(job)
    return await read_job(db, job)


async def worker_authorized(db: AsyncSession, job: IfcImportJob) -> bool:
    project = await db.get(Project, job.project_id)
    membership = await db.scalar(
        select(Membership)
        .where(
            Membership.user_id == job.requested_by,
            Membership.organization_id == job.organization_id,
        )
        .with_for_update()
    )
    if not project or project.organization_id != job.organization_id or not membership:
        return False
    if membership.role == "admin":
        return True
    role = await db.scalar(
        select(ProjectMembership.role)
        .where(
            ProjectMembership.project_id == job.project_id,
            ProjectMembership.user_id == job.requested_by,
        )
        .with_for_update()
    )
    return role in {"manager", "editor"}


def worker_audit(db, job, action, details=None):
    db.add(
        AuditEvent(
            actor_id=job.requested_by,
            organization_id=job.organization_id,
            project_id=job.project_id,
            action=action,
            object_id=job.id,
            details=details or {},
        )
    )


def fail_job(db, job, code, message):
    job.status, job.error_code, job.error_message = "failed", code, message
    job.finished_at = datetime.now(UTC)
    job.claim_token = None
    worker_audit(db, job, "ifc.failed", {"error_code": code, "attempt": job.attempt})


async def claim_job(db: AsyncSession, job_id: UUID):
    project_id = await db.scalar(select(IfcImportJob.project_id).where(IfcImportJob.id == job_id))
    if not project_id or not await db.scalar(
        select(Project).where(Project.id == project_id).with_for_update()
    ):
        return None
    job = await db.scalar(select(IfcImportJob).where(IfcImportJob.id == job_id).with_for_update())
    if not job or job.status != "queued":
        return None
    if not await worker_authorized(db, job):
        fail_job(
            db,
            job,
            "authorization_revoked",
            "The requesting user no longer has project write access.",
        )
        await db.commit()
        return None
    asset = await db.get(Asset, job.asset_id)
    job.status, job.started_at, job.claim_token = "running", datetime.now(UTC), uuid4()
    worker_audit(db, job, "ifc.started", {"attempt": job.attempt})
    await db.commit()
    return job.project_id, job.claim_token, asset.object_key, asset.sha256


def validate_parsed(data: dict, checksum: str):
    if (
        data.get("schema") != "IFC4"
        or data.get("engine_version") != ENGINE_VERSION
        or data.get("source_hash") != checksum
        or data.get("canonical_unit_system") != "SI"
        or data.get("coordinate_system") != "ifc_world_z_up"
    ):
        raise ValueError("Invalid parser provenance")
    elements = data["elements"]
    if not isinstance(elements, list) or not 1 <= len(elements) <= 200:
        raise ValueError("Invalid element limit")
    keys, expressions, guids = set(), set(), set()
    rendered_keys = set()
    quantity_available = quantity_unavailable = 0
    for element in elements:
        key, express = element["key"], element["express_id"]
        if (
            not isinstance(express, int)
            or isinstance(express, bool)
            or express <= 0
            or key != f"ifc:{express}"
            or key in keys
            or express in expressions
        ):
            raise ValueError("Invalid element identity")
        keys.add(key)
        expressions.add(express)
        guid = element["external_guid"]
        if guid is not None:
            if not isinstance(guid, str) or len(guid) != 22 or guid in guids:
                raise ValueError("Invalid external GUID")
            guids.add(guid)
        if any(
            not isinstance(element[field], str) or len(element[field]) > maximum
            for field, maximum in (("name", 100), ("element_type", 30), ("method", 200))
        ):
            raise ValueError("Invalid element text")
        if element["source_type"] != "ifc" or len(element["quantities"]) > 7:
            raise ValueError("Invalid quantity scope")
        if element["geometry"] not in (
            {"primitive": "mesh", "render": True},
            {"primitive": "unavailable", "render": False},
        ):
            raise ValueError("Invalid element geometry state")
        if element["geometry"]["render"]:
            rendered_keys.add(key)
        kinds = set()
        for quantity in element["quantities"]:
            IfcQuantityRead.model_validate(
                {**quantity, "id": uuid4(), "element_id": uuid4(), "element_key": key}
            )
            if (
                quantity["kind"] in kinds
                or len(quantity["kind"]) > 50
                or len(quantity["method"]) > 200
            ):
                raise ValueError("Invalid quantity identity")
            kinds.add(quantity["kind"])
            quantity_available += quantity["status"] == "available"
            quantity_unavailable += quantity["status"] == "unavailable"
            value = quantity["value"]
            if (quantity["status"] == "available") != (value is not None):
                raise ValueError("Invalid quantity missingness")
            if value is not None:
                number = Decimal(value)
                if (
                    not number.is_finite()
                    or number < 0
                    or number >= Decimal("1e24")
                    or number.as_tuple().exponent < -24
                ):
                    raise ValueError("Invalid quantity numeric precision")
    viewer = data["viewer"]
    if (
        viewer["source_hash"] != checksum
        or viewer["schema"] != "ifc-mesh/1.0.0"
        or viewer["engine_version"] != ENGINE_VERSION
        or viewer["coordinate_system"] != "local_x_width_y_up_z_depth"
        or viewer["world_to_view"] != "(x-originX,z-originZ,-(y-originY))"
    ):
        raise ValueError("Invalid viewer provenance")
    origin = viewer["origin_m"]
    if len(origin) != 3 or any(
        isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        for value in origin
    ):
        raise ValueError("Invalid viewer origin")
    total_vertices = total_triangles = 0
    mesh_keys = set()
    for mesh in viewer["meshes"]:
        positions, indices = mesh["positions"], mesh["indices"]
        if (
            mesh["element_key"] not in keys
            or mesh["element_key"] in mesh_keys
            or mesh["express_id"] not in expressions
            or mesh["element_key"] != f"ifc:{mesh['express_id']}"
            or len(positions) % 3
            or len(indices) % 3
        ):
            raise ValueError("Invalid mesh identity")
        mesh_keys.add(mesh["element_key"])
        source = next(element for element in elements if element["key"] == mesh["element_key"])
        if (
            mesh["ifc_guid"] != source["external_guid"]
            or mesh["ifc_class"] != source["element_type"]
            or mesh["name"] != source["name"]
        ):
            raise ValueError("Invalid mesh metadata correspondence")
        if len(mesh["color"]) != 4 or any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 1
            for value in mesh["color"]
        ):
            raise ValueError("Invalid mesh color")
        if not positions or not indices:
            raise ValueError("Empty rendered mesh")
        if any(
            isinstance(value, bool)
            or not isinstance(value, (float, int))
            or not math.isfinite(value)
            for value in positions
        ):
            raise ValueError("Invalid mesh coordinates")
        if any(
            isinstance(index, bool)
            or not isinstance(index, int)
            or index < 0
            or index >= len(positions) // 3
            for index in indices
        ):
            raise ValueError("Invalid mesh indices")
        total_vertices += len(positions) // 3
        total_triangles += len(indices) // 3
    if total_vertices > 250000 or total_triangles > 500000:
        raise ValueError("Mesh resource limit exceeded")
    if mesh_keys != rendered_keys or data["coverage"] != {
        "elements": len(elements),
        "rendered": len(mesh_keys),
        "geometry_unavailable": len(elements) - len(mesh_keys),
        "quantity_available": quantity_available,
        "quantity_unavailable": quantity_unavailable,
    }:
        raise ValueError("Invalid model coverage")
    json.dumps(data, allow_nan=False)


async def publish_job(
    db: AsyncSession, project_id: UUID, job_id: UUID, token: UUID, parsed: dict
) -> bool:
    if not await db.scalar(select(Project).where(Project.id == project_id).with_for_update()):
        return False
    job = await db.scalar(select(IfcImportJob).where(IfcImportJob.id == job_id).with_for_update())
    if not job or job.status != "running" or job.claim_token != token:
        return False
    if not await worker_authorized(db, job):
        fail_job(
            db,
            job,
            "authorization_revoked",
            "The requesting user no longer has project write access.",
        )
        await db.commit()
        return False
    asset = await db.get(Asset, job.asset_id)
    validate_parsed(parsed, asset.sha256)
    digest = hashlib.sha256(
        json.dumps(parsed, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    ids = {element["key"]: uuid4() for element in parsed["elements"]}
    viewer = deepcopy(parsed["viewer"])
    for mesh in viewer["meshes"]:
        mesh["element_id"] = str(ids[mesh["element_key"]])
    viewer_key, viewer_hash = save_viewer(viewer)
    try:
        ordinal = (
            await db.scalar(
                select(func.max(ModelVersion.ordinal)).where(ModelVersion.project_id == project_id)
            )
            or 0
        ) + 1
        version = ModelVersion(
            id=uuid4(),
            project_id=project_id,
            name=job.name,
            ordinal=ordinal,
            source_type="ifc",
            parent_version_id=job.parent_version_id,
            design_status="model_assisted",
            asset_id=asset.id,
        )
        db.add(version)
        await db.flush()
        parameters = {
            **parsed["parameters"],
            "schema": "IFC4",
            "source_hash": asset.sha256,
            "warnings": parsed["warnings"],
            "coverage": parsed["coverage"],
            "viewer_hash": viewer_hash,
        }
        snapshot = DesignSnapshot(
            id=uuid4(),
            model_version_id=version.id,
            original_input={
                "name": job.name,
                "source": job.source,
                "is_demo_data": job.is_demo_data,
                "asset_id": str(asset.id),
                "source_hash": asset.sha256,
                **(
                    {"edit_provenance": job.edit_provenance}
                    if job.edit_provenance is not None
                    else {}
                ),
            },
            parameters=parameters,
            coordinate_system=parsed["coordinate_system"],
            canonical_unit_system="SI",
            engine_version=ENGINE_VERSION,
            content_hash=digest,
            assumptions=parsed["assumptions"],
            exclusions=parsed["exclusions"],
        )
        db.add(snapshot)
        await db.flush()
        for item in parsed["elements"]:
            db.add(
                Element(
                    id=ids[item["key"]],
                    snapshot_id=snapshot.id,
                    key=item["key"],
                    external_guid=item["external_guid"],
                    element_type=item["element_type"],
                    name=item["name"],
                    storey=item["storey"],
                    geometry=item["geometry"],
                    source_type="ifc",
                    method=item["method"],
                    inputs={
                        **item["inputs"],
                        "express_id": item["express_id"],
                        "properties": item["properties"],
                    },
                )
            )
        await db.flush()
        for item in parsed["elements"]:
            for quantity in item["quantities"]:
                db.add(
                    Quantity(
                        id=uuid4(),
                        element_id=ids[item["key"]],
                        **{key: value for key, value in quantity.items() if key != "value"},
                        value=Decimal(quantity["value"]) if quantity["value"] is not None else None,
                    )
                )
        job.status, job.model_version_id = "completed", version.id
        job.viewer_key, job.viewer_hash = viewer_key, viewer_hash
        job.finished_at, job.claim_token = datetime.now(UTC), None
        job.warnings = [*job.warnings, *parsed["warnings"]]
        worker_audit(
            db,
            job,
            "ifc.completed",
            {
                "model_version_id": str(version.id),
                "snapshot_id": str(snapshot.id),
                "source_hash": asset.sha256,
                "viewer_hash": viewer_hash,
                "content_hash": digest,
            },
        )
        await db.flush()
        await read_ifc(db, version)
        await db.commit()
        return True
    except Exception:
        await db.rollback()
        asset_path(viewer_key).unlink(missing_ok=True)
        raise


async def find_ifc(db: AsyncSession, project_id: UUID, version_id: UUID) -> ModelVersion:
    version = await db.scalar(
        select(ModelVersion).where(
            ModelVersion.id == version_id,
            ModelVersion.project_id == project_id,
            ModelVersion.source_type == "ifc",
        )
    )
    if not version:
        raise HTTPException(404, "IFC model version not found")
    return version


async def read_ifc(db: AsyncSession, version: ModelVersion) -> IfcModelRead:
    job = await db.scalar(select(IfcImportJob).where(IfcImportJob.model_version_id == version.id))
    snapshot = await db.scalar(
        select(DesignSnapshot).where(DesignSnapshot.model_version_id == version.id)
    )

    asset = await db.get(Asset, version.asset_id)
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
            .order_by(Element.key, Quantity.kind)
        )
    ).all()
    keys = {element.id: element.key for element in elements}
    return IfcModelRead(
        **{
            field: getattr(version, field)
            for field in (
                "id",
                "project_id",
                "name",
                "ordinal",
                "parent_version_id",
                "source_type",
                "design_status",
                "created_at",
            )
        },
        source=job.source,
        schema="IFC4",
        source_hash=asset.sha256,
        is_demo_data=job.is_demo_data,
        import_job_id=job.id,
        viewer_hash=job.viewer_hash,
        warnings=job.warnings,
        coverage=snapshot.parameters["coverage"],
        snapshot=IfcSnapshotRead(
            **{
                field: getattr(snapshot, field)
                for field in (
                    "id",
                    "model_version_id",
                    "original_input",
                    "parameters",
                    "coordinate_system",
                    "canonical_unit_system",
                    "engine_version",
                    "content_hash",
                    "assumptions",
                    "exclusions",
                )
            },
            elements=[
                IfcElementRead(
                    **{
                        field: getattr(element, field)
                        for field in (
                            "id",
                            "key",
                            "external_guid",
                            "element_type",
                            "name",
                            "storey",
                            "geometry",
                            "source_type",
                            "method",
                            "inputs",
                        )
                    },
                    express_id=element.inputs["express_id"],
                    properties=element.inputs.get("properties", []),
                )
                for element in elements
            ],
            quantities=[
                IfcQuantityRead(
                    **{
                        field: getattr(quantity, field)
                        for field in (
                            "id",
                            "element_id",
                            "kind",
                            "unit",
                            "status",
                            "source_type",
                            "method",
                            "inputs",
                            "warnings",
                        )
                    },
                    element_key=keys[quantity.element_id],
                    value=decimal_string(quantity.value) if quantity.value is not None else None,
                )
                for quantity in quantities
            ],
        ),
    )


async def read_ifc_summary(db: AsyncSession, version: ModelVersion) -> IfcModelSummary:
    job, snapshot, asset = (
        await db.execute(
            select(IfcImportJob, DesignSnapshot, Asset)
            .join(DesignSnapshot, DesignSnapshot.model_version_id == IfcImportJob.model_version_id)
            .join(Asset, Asset.id == IfcImportJob.asset_id)
            .where(IfcImportJob.model_version_id == version.id)
        )
    ).one()
    return IfcModelSummary(
        **{
            field: getattr(version, field)
            for field in (
                "id",
                "project_id",
                "name",
                "ordinal",
                "parent_version_id",
                "source_type",
                "design_status",
                "created_at",
            )
        },
        source=job.source,
        schema="IFC4",
        source_hash=asset.sha256,
        is_demo_data=job.is_demo_data,
        import_job_id=job.id,
        viewer_hash=job.viewer_hash,
        warnings=job.warnings,
        coverage=snapshot.parameters["coverage"],
    )


async def recover_jobs(db: AsyncSession) -> list[UUID]:
    now = datetime.now(UTC)
    stale = (
        await db.scalars(
            select(IfcImportJob.id).where(
                IfcImportJob.status == "running",
                IfcImportJob.started_at
                < now - timedelta(seconds=get_settings().ifc_job_lease_seconds),
            )
        )
    ).all()
    for job_id in stale:
        project_id = await db.scalar(
            select(IfcImportJob.project_id).where(IfcImportJob.id == job_id)
        )
        await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
        job = await db.scalar(
            select(IfcImportJob).where(IfcImportJob.id == job_id).with_for_update()
        )
        if (
            job
            and job.status == "running"
            and job.started_at < now - timedelta(seconds=get_settings().ifc_job_lease_seconds)
        ):
            fail_job(
                db,
                job,
                "interrupted",
                "Processing was interrupted. Review the source and retry explicitly.",
            )
        await db.commit()
    return list(
        (
            await db.scalars(
                select(IfcImportJob.id)
                .where(
                    IfcImportJob.status == "queued",
                    (IfcImportJob.dispatched_at.is_(None))
                    | (IfcImportJob.dispatched_at < now - timedelta(seconds=30)),
                )
                .limit(100)
            )
        ).all()
    )
