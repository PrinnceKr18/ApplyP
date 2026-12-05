"""Celery application. Tasks live in app/workers/tasks/ and are autodiscovered."""

from celery import Celery

from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()
configure_logging(settings)

celery_app = Celery("applyp", broker=str(settings.redis_url), backend=str(settings.redis_url))
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,  # a task is re-delivered if a worker dies mid-run
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=15 * 60,
    task_soft_time_limit=14 * 60,
    result_expires=24 * 60 * 60,
    broker_connection_retry_on_startup=True,
)
# Every task module must be listed here so workers register its tasks.
celery_app.conf.include = ["app.workers.tasks.system", "app.workers.tasks.documents"]
