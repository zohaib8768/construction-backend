"""Scoped, non-persisting matches from verified private photo/IFC evidence."""

from types import SimpleNamespace

from fastapi import HTTPException

from app.projects.access import project_access
from app.sitetwin.corner_service import preview_gray
from app.sitetwin.match_engine import match_pixels
from app.sitetwin.match_schemas import SiteMatchPreview
from app.sitetwin.registration_service import (
    find_registration,
    read_registration,
    registration_sources,
    review_chain,
)
from app.sitetwin.service import find_observation


async def preview_matches(db, auth, project_id, payload):
    await project_access(db, auth, project_id, "write")
    row = await find_registration(db, project_id, payload.reference_registration_id)
    chain = await review_chain(db, project_id, row.id)
    reference = read_registration(row, chain[-1] if chain else None)
    if reference.review_status != "verified":
        raise HTTPException(409, "Choose a currently human-verified reference registration")
    if reference.model_version_id != payload.model_version_id:
        raise HTTPException(422, "Reference registration must use the same immutable IFC version")
    if reference.observation_id == payload.observation_id:
        raise HTTPException(422, "Choose a different target photo observation")
    source_photo, _, source_points, source_provenance = await registration_sources(
        db,
        project_id,
        SimpleNamespace(
            observation_id=reference.observation_id,
            model_version_id=reference.model_version_id,
            points=reference.result.points,
        ),
    )
    if source_provenance != reference.provenance or any(
        source["world_point_m"] != saved.world_point_m
        for source, saved in zip(source_points, reference.result.points, strict=True)
    ):
        raise HTTPException(409, "Reference registration no longer matches its source evidence")
    target_photo, _, points, provenance = await registration_sources(db, project_id, payload)
    if (
        source_photo.photo.source_hash == target_photo.photo.source_hash
        or source_photo.photo.preview_hash == target_photo.photo.preview_hash
    ):
        raise HTTPException(422, "Reference and target must contain different photo pixels")
    lookup = {(p.element_id, p.vertex_index): p.observed_pixel for p in reference.result.points}
    try:
        pixels = [lookup[(p.element_id, p.vertex_index)] for p in payload.points]
    except KeyError as exc:
        raise HTTPException(
            422, "Every selected IFC vertex needs a reviewed reference pixel"
        ) from exc
    source_row = await find_observation(db, project_id, reference.observation_id)
    target_row = await find_observation(db, project_id, payload.observation_id)
    try:
        # Bounded synchronous patches; no detached computation survives cancellation.
        source = preview_gray(str(source_row.preview_key), source_photo.photo)
        target = preview_gray(str(target_row.preview_key), target_photo.photo)
        result = match_pixels(
            payload.calibration.model_dump(mode="json"), points, pixels, source, target
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return SiteMatchPreview(
        **result,
        provenance=provenance,
        reference=dict(
            registration_id=reference.id,
            registration_hash=reference.content_hash,
            review_id=chain[-1].id,
            review_hash=chain[-1].content_hash,
            observation_id=reference.observation_id,
            provenance=source_provenance,
        ),
    )
