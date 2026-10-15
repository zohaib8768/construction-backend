"""Authorized stable comparison-only or explicit review-cutoff attachments."""

import hashlib
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from starlette.responses import Response

from app.accounts.security import Auth
from app.core.db import DB
from app.models.revision_service import find_comparison, read_comparison
from app.projects.access import project_access
from app.reports.revision_renderer import render_revision_report
from app.reports.revision_service import review_prefix

router = APIRouter(prefix="/projects/{project_id}", tags=["reports"])


@router.get(
    "/ifc-comparisons/{comparison_id}/report/",
    response_class=Response,
    responses={
        200: {
            "content": {
                "text/html": {"schema": {"type": "string"}},
                "application/json": {"schema": {"type": "object"}},
            }
        }
    },
)
async def revision_report(
    project_id: UUID,
    comparison_id: UUID,
    auth: Auth,
    db: DB,
    format: Literal["html", "json"] = Query("html"),
    review_id: Annotated[UUID | None, Query()] = None,
):
    await project_access(db, auth, project_id)
    # Never load a changing latest-review pointer into a reproducible attachment.
    comparison = read_comparison(await find_comparison(db, project_id, comparison_id))
    reviews = await review_prefix(db, project_id, comparison_id, review_id) if review_id else []
    content, media_type = render_revision_report(comparison, reviews, format)
    cutoff = f"-review-{review_id}" if review_id else ""
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="ifc-comparison-{comparison_id}{cutoff}.{format}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Report-SHA256": hashlib.sha256(content.encode()).hexdigest(),
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; sandbox",
        },
    )
