"""Private, non-persisting proposals from verified canonical preview bytes."""

import numpy as np
from fastapi import HTTPException
from PIL import Image

from app.models.storage import open_asset
from app.projects.access import project_access
from app.sitetwin.corner_engine import suggest_pixels
from app.sitetwin.corner_schemas import SiteCornerPreview
from app.sitetwin.registration_engine import validate_calibration
from app.sitetwin.registration_service import registration_sources
from app.sitetwin.service import find_observation
from app.sitetwin.storage import MAX_PREVIEW_BYTES


def preview_gray(key, photo):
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
                    raise ValueError("Unsupported canonical preview")
                if image.mode == "RGBA" and image.getchannel("A").getextrema() != (255, 255):
                    raise HTTPException(
                        422,
                        "Transparent previews do not support corner suggestions; use manual reference pixels",
                    )
                return np.asarray(image.convert("L"), dtype=np.uint8)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(
            409, "Saved canonical preview is unavailable for image analysis"
        ) from exc


async def preview_corners(db, auth, project_id, payload):
    await project_access(db, auth, project_id, "write")
    observation, _, points, provenance = await registration_sources(db, project_id, payload)
    calibration = payload.calibration.model_dump(mode="json")
    try:
        validate_calibration(calibration, observation.photo.width, observation.photo.height)
        row = await find_observation(db, project_id, payload.observation_id)
        # Synchronous bounded decode/patch analysis: one analysis per API process,
        # no detached thread surviving cancellation or holding source buffers.
        gray = preview_gray(str(row.preview_key), observation.photo)
        result = suggest_pixels(calibration, points, gray)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return SiteCornerPreview(**result, provenance=provenance)
