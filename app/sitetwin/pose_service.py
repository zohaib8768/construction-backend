from fastapi import HTTPException

from app.projects.access import project_access
from app.sitetwin.pose_engine import estimate_pose
from app.sitetwin.pose_schemas import SitePosePreview
from app.sitetwin.registration_service import registration_sources


async def preview_pose(db, auth, project_id, payload):
    await project_access(db, auth, project_id, "write")
    observation, _, points, provenance = await registration_sources(db, project_id, payload)
    try:
        estimated = estimate_pose(
            payload.intrinsics.model_dump(mode="json"),
            points,
            observation.photo.width,
            observation.photo.height,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return SitePosePreview(**estimated, provenance=provenance)
