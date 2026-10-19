from uuid import UUID

from fastapi import APIRouter

from app.accounts.security import Auth
from app.core.db import DB
from app.models.edit_schemas import EditApply, EditInput, EditPreview
from app.models.edit_service import apply, preview
from app.models.ifc_schemas import IfcJobRead

router = APIRouter(
    prefix="/projects/{project_id}/ifc-models/{version_id}", tags=["IFC placement edits"]
)


@router.post("/edit-preview/", response_model=EditPreview)
async def edit_preview(project_id: UUID, version_id: UUID, payload: EditInput, auth: Auth, db: DB):
    return await preview(db, auth, project_id, version_id, payload)


@router.post("/edits/", response_model=IfcJobRead, status_code=202)
async def create_edit(project_id: UUID, version_id: UUID, payload: EditApply, auth: Auth, db: DB):
    return await apply(db, auth, project_id, version_id, payload)
