import hashlib
import json
import math
import os
import stat
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.audit.service import record
from app.models.ifc_models import IfcImportJob
from app.models.ifc_service import ENGINE_VERSION as IFC_ENGINE_VERSION
from app.models.ifc_service import find_ifc, read_ifc
from app.models.models import Asset
from app.models.storage import asset_path, open_asset
from app.projects.access import project_access
from app.sitetwin.registration_engine import (
    ENGINE_VERSION,
    NEAR_PLANE_M,
    validate_and_project,
    validate_calibration,
    viewer_to_world,
)
from app.sitetwin.registration_models import SiteRegistration, SiteRegistrationReview
from app.sitetwin.registration_schemas import (
    SiteRegistrationProvenance,
    SiteRegistrationRead,
    SiteRegistrationReferenceVertices,
    SiteRegistrationResult,
    SiteRegistrationReviewRead,
)
from app.sitetwin.security import publication_auth
from app.sitetwin.service import content_hash, find_observation, read_observation

MAX_REGISTRATIONS = 200
MAX_REVIEWS = 500
MAX_VIEWER_BYTES = 32 * 1024 * 1024


def registration_hash(value):
    return content_hash(
        value.model_dump(mode="json", exclude={"content_hash", "review_status", "latest_review_id"})
    )


def review_hash(value):
    return content_hash(value.model_dump(mode="json", exclude={"content_hash"}))


def read_registration(row, latest=None):
    try:
        value = SiteRegistrationRead(
            **{
                key: getattr(row, key)
                for key in SiteRegistrationRead.model_fields
                if key not in {"review_status", "latest_review_id"}
            },
            review_status=latest.status_after if latest else "needs_review",
            latest_review_id=latest.id if latest else None,
        )
    except ValidationError as exc:
        raise HTTPException(409, "Saved registration does not match its pinned contract") from exc
    if value.engine_version != ENGINE_VERSION or value.content_hash != registration_hash(value):
        raise HTTPException(409, "Saved registration provenance does not match")
    try:
        width, height = value.provenance.image_width, value.provenance.image_height
        validate_calibration(value.calibration.model_dump(mode="json"), width, height)
        for point in value.result.points:
            if not (
                0 <= point.observed_pixel[0] < width and 0 <= point.observed_pixel[1] < height
            ) or any(abs(number) > 100000 for number in point.world_point_m):
                raise ValueError("Frozen source coordinates unsupported")
            if (point.camera_point_m[2] <= NEAR_PLANE_M) != (point.status == "behind_camera"):
                raise ValueError("Frozen depth status incoherent")
            if point.projected_pixel is not None:
                inside = (
                    0 <= point.projected_pixel[0] < width and 0 <= point.projected_pixel[1] < height
                )
                if inside != (point.status == "projected"):
                    raise ValueError("Frozen image status incoherent")
                expected_residual = math.hypot(
                    point.projected_pixel[0] - point.observed_pixel[0],
                    point.projected_pixel[1] - point.observed_pixel[1],
                )
                if not math.isclose(
                    point.residual_px, expected_residual, rel_tol=1e-12, abs_tol=1e-12
                ):
                    raise ValueError("Frozen point residual incoherent")
        if not value.result.unsupported_count:
            residuals = [point.residual_px for point in value.result.points]
            expected_max = max(residuals)
            expected_rmse = math.sqrt(
                math.fsum(residual**2 for residual in residuals) / len(residuals)
            )
            if not math.isclose(
                value.result.max_residual_px, expected_max, rel_tol=1e-12, abs_tol=1e-12
            ) or not math.isclose(
                value.result.rmse_px, expected_rmse, rel_tol=1e-12, abs_tol=1e-12
            ):
                raise ValueError("Frozen aggregate diagnostics incoherent")
    except (ValueError, OverflowError) as exc:
        raise HTTPException(
            409, "Saved registration diagnostics do not match their pinned contract"
        ) from exc
    return value


def read_review(row):
    try:
        value = SiteRegistrationReviewRead.model_validate(row)
    except ValidationError as exc:
        raise HTTPException(
            409, "Saved registration review does not match its pinned contract"
        ) from exc
    if value.engine_version != ENGINE_VERSION or value.content_hash != review_hash(value):
        raise HTTPException(409, "Saved registration review provenance does not match")
    return value


async def find_registration(db, project_id, registration_id):
    row = await db.scalar(
        select(SiteRegistration).where(
            SiteRegistration.id == registration_id, SiteRegistration.project_id == project_id
        )
    )
    if row is None:
        raise HTTPException(404, "Site registration not found")
    return row


def finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nonfinite viewer number")
    return number


def reject_constant(_):
    raise ValueError("Nonfinite viewer number")


def read_viewer(key, expected_hash):
    """Read one bounded non-symlink handle, verify bytes, then parse plain JSON."""
    try:
        descriptor = os.open(
            asset_path(key), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        )
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_VIEWER_BYTES:
                raise ValueError("Unsafe viewer")
            raw = handle.read(MAX_VIEWER_BYTES + 1)
        if (
            len(raw) > MAX_VIEWER_BYTES
            or len(raw) != info.st_size
            or hashlib.sha256(raw).hexdigest() != expected_hash
        ):
            raise ValueError("Viewer integrity mismatch")
        value = json.loads(raw, parse_float=finite_number, parse_constant=reject_constant)
        if not isinstance(value, dict):
            raise ValueError("Viewer is not an object")
        return value
    except (OSError, ValueError, RecursionError) as exc:
        raise HTTPException(
            409, "Saved IFC viewer is unavailable or its provenance does not match"
        ) from exc


async def load_ifc_evidence(db, project_id, model_version_id):
    version = await find_ifc(db, project_id, model_version_id)
    try:
        model = await read_ifc(db, version)
        job = await db.scalar(
            select(IfcImportJob).where(
                IfcImportJob.model_version_id == model_version_id,
                IfcImportJob.project_id == project_id,
                IfcImportJob.status == "completed",
            )
        )
        asset = await db.get(Asset, version.asset_id)
        if (
            not job
            or not asset
            or asset.project_id != project_id
            or job.asset_id != asset.id
            or model.snapshot.model_version_id != version.id
            or model.snapshot.engine_version != IFC_ENGINE_VERSION
            or job.engine_version != IFC_ENGINE_VERSION
            or model.snapshot.original_input.get("source_hash") != model.source_hash
            or model.snapshot.parameters.get("source_hash") != model.source_hash
            or model.snapshot.parameters.get("viewer_hash") != model.viewer_hash
            or model.source_hash != asset.sha256
            or not job.viewer_key
        ):
            raise ValueError("Source coherence mismatch")
        with open_asset(asset.object_key, asset.sha256, asset.size):
            pass
        viewer = read_viewer(job.viewer_key, model.viewer_hash)
        if (
            viewer.get("schema") != "ifc-mesh/1.0.0"
            or viewer.get("engine_version") != IFC_ENGINE_VERSION
            or viewer.get("source_hash") != model.source_hash
            or viewer.get("coordinate_system") != "local_x_width_y_up_z_depth"
            or viewer.get("world_to_view") != "(x-originX,z-originZ,-(y-originY))"
        ):
            raise ValueError("Viewer coordinate provenance mismatch")
        origin = viewer.get("origin_m")
        viewer_to_world([0, 0, 0], origin)
        meshes = viewer.get("meshes")
        if not isinstance(meshes, list) or len(meshes) > 200:
            raise ValueError("Viewer mesh bound")
        elements = {str(element.id): element for element in model.snapshot.elements}
        mapped = {}
        vertices = 0
        for mesh in meshes:
            identity = mesh.get("element_id")
            element = elements.get(identity)
            positions = mesh.get("positions")
            if (
                not element
                or identity in mapped
                or mesh.get("element_key") != element.key
                or mesh.get("express_id") != element.express_id
                or mesh.get("ifc_guid") != element.external_guid
                or mesh.get("ifc_class") != element.element_type
                or mesh.get("name") != element.name
                or not isinstance(positions, list)
                or not positions
                or len(positions) % 3
            ):
                raise ValueError("Viewer element correspondence mismatch")
            vertices += len(positions) // 3
            if vertices > 250000 or any(
                type(number) not in (int, float) or not math.isfinite(number)
                for number in positions
            ):
                raise ValueError("Viewer vertex bound")
            mapped[identity] = mesh
        return model, viewer, mapped
    except (ValidationError, ValueError, TypeError, AttributeError, KeyError) as exc:
        raise HTTPException(409, "Saved IFC source evidence cannot support registration") from exc


def selected_vertex(meshes, element_id, index, origin):
    mesh = meshes.get(str(element_id))
    if mesh is None:
        raise HTTPException(422, "Selected element has no supported saved IFC mesh in this model")
    if index >= len(mesh["positions"]) // 3:
        raise HTTPException(422, "Selected vertex index is outside the saved element mesh")
    try:
        return viewer_to_world(mesh["positions"][index * 3 : index * 3 + 3], origin)
    except ValueError as exc:
        raise HTTPException(
            422, "Selected IFC coordinates exceed the supported registration bounds"
        ) from exc


async def reference_vertices(db, project_id, model_version_id, element_id, offset, limit):
    model, viewer, meshes = await load_ifc_evidence(db, project_id, model_version_id)
    element = next(
        (element for element in model.snapshot.elements if element.id == element_id), None
    )
    if element is None:
        raise HTTPException(404, "IFC element not found in selected model")
    mesh = meshes.get(str(element_id))
    if mesh is None:
        raise HTTPException(422, "Selected element has no supported saved IFC mesh")
    total = len(mesh["positions"]) // 3
    return SiteRegistrationReferenceVertices(
        model_version_id=model.id,
        snapshot_id=model.snapshot.id,
        snapshot_hash=model.snapshot.content_hash,
        ifc_source_hash=model.source_hash,
        viewer_hash=model.viewer_hash,
        element_id=element_id,
        element_key=element.key,
        total=total,
        offset=offset,
        limit=limit,
        items=[
            {
                "vertex_index": index,
                "world_point_m": selected_vertex(meshes, element_id, index, viewer["origin_m"]),
            }
            for index in range(offset, min(total, offset + limit))
        ],
    )


async def registration_sources(db, project_id, payload):
    """Resolve current scoped immutable sources; never trust client world coordinates."""
    observation_row = await find_observation(db, project_id, payload.observation_id)
    observation = read_observation(observation_row)
    for prefix in ("source", "preview"):
        with open_asset(
            str(getattr(observation_row, f"{prefix}_key")),
            getattr(observation.photo, f"{prefix}_hash"),
            getattr(observation.photo, f"{prefix}_size_bytes"),
        ):
            pass
    model, viewer, meshes = await load_ifc_evidence(db, project_id, payload.model_version_id)
    points = []
    for point in payload.points:
        if not any(element.id == point.element_id for element in model.snapshot.elements):
            raise HTTPException(404, "IFC reference element not found in selected model")
        points.append(
            {
                **point.model_dump(mode="json"),
                "world_point_m": selected_vertex(
                    meshes, point.element_id, point.vertex_index, viewer["origin_m"]
                ),
            }
        )
    provenance = SiteRegistrationProvenance(
        observation_hash=observation.content_hash,
        photo_source_hash=observation.photo.source_hash,
        photo_preview_hash=observation.photo.preview_hash,
        image_width=observation.photo.width,
        image_height=observation.photo.height,
        snapshot_id=model.snapshot.id,
        snapshot_hash=model.snapshot.content_hash,
        ifc_source_hash=model.source_hash,
        viewer_hash=model.viewer_hash,
        photo_is_demo_data=observation.is_demo_data,
        model_is_demo_data=model.is_demo_data,
    )
    return observation, model, points, provenance


async def create_registration(db, auth, project_id, payload):
    await project_access(db, auth, project_id, "write")
    auth, role = await publication_auth(db, auth, project_id, "write")
    count = await db.scalar(
        select(func.count())
        .select_from(SiteRegistration)
        .where(SiteRegistration.project_id == project_id)
    )
    if count >= MAX_REGISTRATIONS:
        raise HTTPException(429, "This project has reached its supported 200-registration limit")
    observation, model, points, provenance = await registration_sources(db, project_id, payload)
    calibration = payload.calibration.model_dump(mode="json")
    try:
        result = SiteRegistrationResult.model_validate(
            validate_and_project(
                calibration, points, observation.photo.width, observation.photo.height
            )
        )
    except ValueError as exc:
        raise HTTPException(
            422, "Supplied correspondences cannot be projected within supported registration scope"
        ) from exc
    ordinal = (
        await db.scalar(
            select(func.max(SiteRegistration.ordinal)).where(
                SiteRegistration.project_id == project_id
            )
        )
        or 0
    ) + 1
    row = SiteRegistration(
        id=uuid4(),
        created_at=datetime.now(UTC),
        project_id=project_id,
        ordinal=ordinal,
        observation_id=observation.id,
        model_version_id=model.id,
        name=payload.name,
        actor_id=auth.user.id,
        actor_email=auth.user.email,
        actor_role=role,
        engine_version=ENGINE_VERSION,
        content_hash="",
        calibration=calibration,
        result=result.model_dump(mode="json"),
        provenance=provenance.model_dump(mode="json"),
    )
    value = SiteRegistrationRead(
        **{
            key: getattr(row, key)
            for key in SiteRegistrationRead.model_fields
            if key not in {"review_status", "latest_review_id"}
        }
    )
    row.content_hash = registration_hash(value)
    if auth.session.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "Session expired or revoked")
    db.add(row)
    await db.flush()
    saved = read_registration(row)
    record(
        db,
        auth,
        "sitetwin.registration.created",
        row.id,
        project_id,
        {
            "ordinal": ordinal,
            "observation_id": str(observation.id),
            "model_version_id": str(model.id),
            "content_hash": row.content_hash,
            "engine_version": ENGINE_VERSION,
            "unsupported_count": result.unsupported_count,
        },
    )
    await db.commit()
    return saved


async def review_chain(db, project_id, registration_id, review_id=None):
    registration = read_registration(await find_registration(db, project_id, registration_id))
    cutoff = None
    if review_id:
        cutoff = await db.scalar(
            select(SiteRegistrationReview).where(
                SiteRegistrationReview.id == review_id,
                SiteRegistrationReview.project_id == project_id,
                SiteRegistrationReview.registration_id == registration_id,
            )
        )
        if cutoff is None:
            raise HTTPException(404, "Site registration review not found")
    query = select(SiteRegistrationReview).where(
        SiteRegistrationReview.project_id == project_id,
        SiteRegistrationReview.registration_id == registration_id,
    )
    if cutoff:
        query = query.where(SiteRegistrationReview.ordinal <= cutoff.ordinal)
    rows = (
        await db.scalars(query.order_by(SiteRegistrationReview.ordinal).limit(MAX_REVIEWS + 1))
    ).all()
    if len(rows) > MAX_REVIEWS:
        raise HTTPException(409, "Saved registration review chain exceeds its supported bound")
    result, previous, status = [], None, "needs_review"
    for ordinal, row in enumerate(rows, 1):
        review = read_review(row)
        if review.decision == "verify":
            if not review.confirm_review or registration.result.unsupported_count:
                raise HTTPException(409, "Saved registration verification has unsupported evidence")
            status = "verified"
        elif review.decision == "reject":
            status = "rejected"
        if (
            review.ordinal != ordinal
            or review.previous_review_id != (previous.id if previous else None)
            or review.previous_review_hash != (previous.content_hash if previous else None)
            or review.registration_hash != registration.content_hash
            or review.status_after != status
        ):
            raise HTTPException(
                409, "Saved registration review chain does not match its provenance"
            )
        result.append(review)
        previous = review
    if cutoff and (not result or result[-1].id != cutoff.id):
        raise HTTPException(409, "Saved registration review cutoff is incomplete")
    return result


async def create_review(db, auth, project_id, registration_id, payload):
    await project_access(db, auth, project_id, "review")
    auth, role = await publication_auth(db, auth, project_id, "review")
    registration = read_registration(await find_registration(db, project_id, registration_id))
    chain = await review_chain(db, project_id, registration_id)
    previous = chain[-1] if chain else None
    if payload.expected_review_id != (previous.id if previous else None):
        raise HTTPException(
            409, "Review history changed; refresh the latest review before submitting"
        )
    if len(chain) >= MAX_REVIEWS:
        raise HTTPException(429, "This registration has reached its supported 500-review limit")
    if payload.decision == "verify" and registration.result.unsupported_count:
        raise HTTPException(
            409, "Unsupported behind-camera or outside-image references prevent verification"
        )
    status = previous.status_after if previous else "needs_review"
    if payload.decision == "verify":
        status = "verified"
    elif payload.decision == "reject":
        status = "rejected"
    row = SiteRegistrationReview(
        id=uuid4(),
        created_at=datetime.now(UTC),
        project_id=project_id,
        registration_id=registration_id,
        ordinal=len(chain) + 1,
        actor_id=auth.user.id,
        actor_email=auth.user.email,
        actor_role=role,
        decision=payload.decision,
        comment=payload.comment,
        confirm_review=payload.confirm_review,
        previous_review_id=previous.id if previous else None,
        registration_hash=registration.content_hash,
        previous_review_hash=previous.content_hash if previous else None,
        status_after=status,
        engine_version=ENGINE_VERSION,
        content_hash="",
    )
    row.content_hash = review_hash(SiteRegistrationReviewRead.model_validate(row))
    if auth.session.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "Session expired or revoked")
    db.add(row)
    await db.flush()
    saved = read_review(row)
    record(
        db,
        auth,
        "sitetwin.registration.reviewed",
        row.id,
        project_id,
        {
            "registration_id": str(registration_id),
            "ordinal": row.ordinal,
            "decision": row.decision,
            "status_after": status,
            "content_hash": row.content_hash,
            "registration_hash": row.registration_hash,
        },
    )
    await db.commit()
    return saved
