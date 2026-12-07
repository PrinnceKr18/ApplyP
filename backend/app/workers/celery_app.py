"""Celery application. Tasks live in app/workers/tasks/ and are autodiscovered."""

from celery import Celery
from celery.signals import beat_init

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
celery_app.conf.include = [
    "app.workers.tasks.system",
    "app.workers.tasks.documents",
    "app.workers.tasks.discovery",
    "app.workers.tasks.matching",
    "app.workers.tasks.generated",
]
# Run by the `beat` service. Each source is fetched only when it is due
# (APPLYP_DISCOVERY_INTERVAL_HOURS), so a frequent check costs nothing extra.
celery_app.conf.beat_schedule = {
    "discovery-schedule-due": {"task": "discovery.schedule_due", "schedule": 15 * 60.0},
    # Embeds any job that has no embedding yet (new or changed). Cheap when there are none.
    "matching-embed-jobs": {"task": "matching.embed_jobs", "schedule": 15 * 60.0},
}


@beat_init.connect
def _schedule_on_start(sender: object, **_: object) -> None:
    """Check for due sources as soon as beat starts, not one interval later."""
    celery_app.send_task("discovery.schedule_due")
