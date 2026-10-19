"""Explicit preview/apply orchestration; native IFC bytes never enter an AI provider."""

import base64
import hashlib
import io
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from app.core.config import get_settings
from app.design.models import Element
from app.models.edit_schemas import ENGINE_VERSION, EditPreview
from app.models.ifc_sandbox import SandboxError, edit_isolated
from app.models.ifc_schemas import IfcUploadInput
from app.models.ifc_service import create_upload, find_ifc, read_ifc
from app.models.models import Asset
from app.models.storage import asset_path
from app.projects.access import project_access
from app.projects.publication import publication_auth


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


@asynccontextmanager
async def native_slot(project_id):
    """One edit process globally, six attempts/project/minute, fail closed on Redis outage."""
    token, key = str(uuid4()), "ifc-edit:active"
    async with Redis.from_url(get_settings().redis_url, socket_timeout=3) as redis:
        try:
            count = await redis.eval(
                "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n",
                1,
                f"ifc-edit:rate:{project_id}",
            )
            if count > 6:
                raise HTTPException(429, "IFC edit limit reached; retry in one minute")
            if not await redis.set(key, token, nx=True, ex=180):
                raise HTTPException(429, "A native IFC edit is already running")
        except RedisError as exc:
            raise HTTPException(503, "IFC edit resource limits are unavailable") from exc
        try:
            yield
        finally:
            try:
                await redis.eval(
                    "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) end; return 0",
                    1,
                    key,
                    token,
                )
            except RedisError:
                pass


async def compute(db, auth, project_id, version_id, payload):
    await project_access(db, auth, project_id, "write")
    version = await find_ifc(db, project_id, version_id)
    model = await read_ifc(db, version)
    if model.source_hash != payload.source_hash:
        raise HTTPException(409, "IFC source hash changed; reload the source version")
    element = await db.scalar(
        select(Element).where(
            Element.id == payload.element_id, Element.snapshot_id == model.snapshot.id
        )
    )
    if element is None:
        raise HTTPException(404, "Element does not belong to the selected IFC source")
    asset = await db.get(Asset, version.asset_id)
    source_path, express_id = asset_path(asset.object_key), element.inputs["express_id"]
    source_hash, snapshot_hash, is_demo = (
        model.source_hash,
        model.snapshot.content_hash,
        model.is_demo_data,
    )
    identity = SimpleNamespace(
        user=SimpleNamespace(id=auth.user.id), session=SimpleNamespace(id=auth.session.id)
    )
    await db.rollback()  # No transaction/row locks are held during native parsing.
    try:
        async with native_slot(project_id):
            native = await run_in_threadpool(
                edit_isolated, source_path, source_hash, express_id, payload.translation_m
            )
    except SandboxError as exc:
        raise HTTPException(422, f"Isolated IFC edit failed: {exc.message}") from exc
    fresh, _ = await publication_auth(db, identity, project_id, "write")
    current = await read_ifc(db, await find_ifc(db, project_id, version_id))
    if current.source_hash != source_hash or current.snapshot.content_hash != snapshot_hash:
        raise HTTPException(409, "IFC source provenance changed during editing")
    report = EditPreview(
        status=native["status"],
        reason=native["reason"],
        source_model_version_id=version_id,
        element_id=payload.element_id,
        source_hash=source_hash,
        snapshot_hash=snapshot_hash,
        translation_m=payload.translation_m,
        output_hash=native["output_hash"],
        validation=native["validation"],
        proof_hash=None,
    ).model_dump(mode="json")
    raw = None
    if native["status"] == "validated":
        try:
            raw = base64.b64decode(native["edited_base64"], validate=True)
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, "Native edited artifact is invalid") from exc
        if (
            not raw
            or len(raw) > 10 * 1024 * 1024
            or hashlib.sha256(raw).hexdigest() != native["output_hash"]
        ):
            raise HTTPException(422, "Native edited artifact integrity check failed")
        report["proof_hash"] = digest(report)
    return report, raw, fresh, is_demo


async def preview(db, auth, project_id, version_id, payload):
    report, _, _, _ = await compute(db, auth, project_id, version_id, payload)
    return report


async def apply(db, auth, project_id, version_id, payload):
    report, raw, fresh, is_demo = await compute(db, auth, project_id, version_id, payload)
    if report["status"] != "validated":
        raise HTTPException(422, f"Unsupported IFC edit: {report['reason']}")
    if (
        report["output_hash"] != payload.expected_output_hash
        or report["proof_hash"] != payload.expected_proof_hash
    ):
        raise HTTPException(
            409, "IFC preview is stale; preview and review the exact operation again"
        )
    proof = report | {"reason": payload.reason, "confirm_human_review": True}
    upload = UploadFile(
        io.BytesIO(raw),
        filename="reviewed-column-translation.ifc",
        headers=Headers({"content-type": "application/x-step"}),
    )
    metadata = IfcUploadInput(
        name="Reviewed column translation",
        source=f"Local {ENGINE_VERSION}; original model {version_id}; professional review required",
        is_demo_data=is_demo,
        idempotency_key=payload.idempotency_key,
    )
    return await create_upload(
        db, fresh, project_id, metadata, upload, parent_version_id=version_id, edit_provenance=proof
    )
