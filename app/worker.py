from celery import Celery

from app.core.config import get_settings

celery_app = Celery("construction", broker=get_settings().redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_time_limit=300,
    task_soft_time_limit=270,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    imports=("app.models.ifc_tasks",),
    beat_schedule={"dispatch-ifc-queue": {"task": "ifc.dispatch", "schedule": 15.0}},
)


@celery_app.task(name="system.ping")
def ping():
    """Operational smoke task; IFC business jobs enforce current project write access."""
    return "pong"
