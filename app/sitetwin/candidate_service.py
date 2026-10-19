"""Consented first-photo candidate review, without runtime domain writes."""

import hashlib
import io
from types import SimpleNamespace

from fastapi import HTTPException
from PIL import Image

from app.assistant.service import inference_slot
from app.models.storage import open_asset
from app.projects.access import project_access
from app.sitetwin.candidate_schemas import SiteCandidatePreview
from app.sitetwin.registration_service import load_ifc_evidence, registration_sources
from app.sitetwin.security import publication_auth
from app.sitetwin.service import find_observation
from app.sitetwin.storage import MAX_PREVIEW_BYTES
from app.sitetwin.visibility_engine import candidates
from app.sitetwin.vision_provider import CLASSES, enabled_provider, review_appearance

LIMITATIONS = [
    "Appearance compatibility is an AI suggestion, not identified IFC correspondence or observed pixels. Review native vertices and enter correspondences manually.",
    "Visibility tests at most eight triangle-centroid rays per element against saved model triangles. Unmodelled objects, unsampled surfaces and real-site visibility are unknown.",
    "The supplied camera is not fitted or corrected. Wrong calibration, repeated objects, omitted model elements and low image detail can invalidate suggestions.",
    "No real-site accuracy, progress percentage, engineering certification or cost/schedule impact is established. Nothing is saved or approved.",
]


def thumbnail_bytes(key, photo):
    if not 0 < photo.preview_size_bytes <= MAX_PREVIEW_BYTES:
        raise HTTPException(409, "Saved preview exceeds supported analysis bounds")
    try:
        with open_asset(key, photo.preview_hash, photo.preview_size_bytes) as handle:
            with Image.open(handle, formats=("PNG",)) as image:
                if (
                    image.size != (photo.width, photo.height)
                    or image.mode not in ("RGB", "RGBA")
                    or image.n_frames != 1
                ):
                    raise ValueError("Unsupported preview")
                if image.mode == "RGBA" and image.getchannel("A").getextrema() != (255, 255):
                    raise HTTPException(
                        422, "Transparent previews do not support photo candidate review"
                    )
                image = image.convert("RGB")
                image.thumbnail((512, 512), Image.Resampling.LANCZOS)
                image = Image.frombytes("RGB", image.size, image.tobytes())
                output = io.BytesIO()
                image.save(output, format="PNG")  # Fresh image: no source metadata/EXIF.
                return output.getvalue(), image.width, image.height
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(409, "Saved preview is unavailable for photo candidate review") from exc


async def sources(db, project_id, payload):
    # Reuse the complete source-integrity path with no client-supplied vertices.
    observation, model, _, provenance = await registration_sources(
        db,
        project_id,
        SimpleNamespace(
            observation_id=payload.observation_id,
            model_version_id=payload.model_version_id,
            points=[],
        ),
    )
    _, viewer, meshes = await load_ifc_evidence(db, project_id, payload.model_version_id)
    elements = {str(element.id): element for element in model.snapshot.elements}
    if any(str(value) not in elements for value in payload.element_ids):
        raise HTTPException(404, "Selected IFC element not found in this model")
    # A partial viewer cannot support an occlusion claim against the whole saved model.
    if set(elements) != set(meshes):
        raise HTTPException(422, "Candidate visibility requires meshes for every saved IFC element")
    row = await find_observation(db, project_id, payload.observation_id)
    return observation, provenance, viewer, meshes, elements, str(row.preview_key)


async def preview_candidates(db, auth, project_id, payload):
    await project_access(db, auth, project_id, "write")
    enabled_provider()  # Fail explicitly for disabled/unconfigured/unsupported providers.
    async with inference_slot(project_id):
        return await _preview_candidates(db, auth, project_id, payload)


async def _preview_candidates(db, auth, project_id, payload):
    observation, provenance, viewer, meshes, elements, preview_key = await sources(
        db, project_id, payload
    )
    calibration = payload.calibration.model_dump(mode="json")
    try:
        # Compare against ALL model elements, so omitting a competing selection does not bypass ambiguity.
        all_candidates = candidates(
            calibration,
            meshes,
            viewer["origin_m"],
            [(key, element.element_type) for key, element in elements.items()],
            observation.photo.width,
            observation.photo.height,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    by_id = {item["element_id"]: item for item in all_candidates}
    selected = [by_id[str(value)] for value in payload.element_ids]
    eligible = [
        (index, item)
        for index, item in enumerate(selected)
        if item["geometry_status"] == "sampled_visible"
        and item["assessment"] != "ambiguous"
        and item["ifc_class"] in CLASSES
    ]
    image, width, height = thumbnail_bytes(preview_key, observation.photo)
    photo_width, photo_height = observation.photo.width, observation.photo.height
    identity = SimpleNamespace(
        user=SimpleNamespace(id=auth.user.id), session=SimpleNamespace(id=auth.session.id)
    )
    trace = None
    # End read transactions before network inference; no database locks span the call.
    await db.rollback()
    if eligible:
        context = [
            {
                "candidate_index": index,
                "ifc_class": item["ifc_class"],
                "projected_bounds_px": [
                    value * (width / photo_width if axis % 2 == 0 else height / photo_height)
                    for axis, value in enumerate(item["projected_bounds_px"])
                ],
            }
            for index, item in eligible
        ]
        plan, trace = await review_appearance(image, width, height, context)
        for assessment in plan.assessments:
            selected[assessment.candidate_index]["assessment"] = assessment.assessment
    await publication_auth(db, identity, project_id, "write")
    # Rehash original photo, preview, IFC and native mesh after the await boundary.
    _, current, _, _, _, _ = await sources(db, project_id, payload)
    if current != provenance:
        raise HTTPException(
            409, "Photo/model evidence changed during candidate review; request again"
        )
    return SiteCandidatePreview(
        observation_id=payload.observation_id,
        model_version_id=payload.model_version_id,
        calibration=payload.calibration,
        provenance=provenance,
        candidates=selected,
        provider=trace,
        thumbnail_hash=hashlib.sha256(image).hexdigest() if trace else None,
        thumbnail_width=width if trace else None,
        thumbnail_height=height if trace else None,
        limitations=LIMITATIONS,
    )
