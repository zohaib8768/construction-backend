import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.models.ifc_models import IfcImportJob
from app.models.ifc_sandbox import SandboxError, parse_isolated
from app.models.ifc_service import claim_job, fail_job, publish_job, recover_jobs
from app.models.storage import asset_path
from app.projects.models import Project
from app.worker import celery_app

logger = logging.getLogger("ifc.jobs")


def task_sessions():
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def dispatch_job(job_id: UUID) -> bool:
    try:
        await run_in_threadpool(import_ifc.apply_async, args=[str(job_id)], retry=False)
    except Exception:
        logger.warning("IFC dispatch unavailable; durable queue retained")
        return False
    engine, factory = task_sessions()
    try:
        async with factory() as db:
            job = await db.scalar(
                select(IfcImportJob).where(IfcImportJob.id == job_id).with_for_update()
            )
            if job and job.status == "queued":
                job.dispatched_at = datetime.now(UTC)
                await db.commit()
    finally:
        await engine.dispose()
    return True


async def process_job(job_id: UUID):
    engine, factory = task_sessions()
    try:
        async with factory() as db:
            claim = await claim_job(db, job_id)
        if not claim:
            return
        project_id, token, source_key, checksum = claim
        try:
            parsed = await run_in_threadpool(parse_isolated, asset_path(source_key), checksum)
            async with factory() as db:
                await publish_job(db, project_id, job_id, token, parsed)
        except Exception as exc:
            code = exc.code if isinstance(exc, SandboxError) else "parser_failure"
            message = (
                exc.message
                if isinstance(exc, SandboxError)
                else "Import could not be completed. Review the source before retrying."
            )
            async with factory() as db:
                if await db.scalar(
                    select(Project).where(Project.id == project_id).with_for_update()
                ):
                    job = await db.scalar(
                        select(IfcImportJob).where(IfcImportJob.id == job_id).with_for_update()
                    )
                    if job and job.status == "running" and job.claim_token == token:
                        fail_job(db, job, code, message)
                        await db.commit()
            logger.warning("IFC processing failed code=%s", code)
    finally:
        await engine.dispose()


@celery_app.task(name="ifc.import", acks_late=True, reject_on_worker_lost=True)
def import_ifc(job_id: str):
    asyncio.run(process_job(UUID(job_id)))


async def dispatch_queued():
    engine, factory = task_sessions()
    try:
        async with factory() as db:
            queued = await recover_jobs(db)
    finally:
        await engine.dispose()
    for job_id in queued:
        await dispatch_job(job_id)


@celery_app.task(name="ifc.dispatch")
def dispatch_pending():
    asyncio.run(dispatch_queued())
