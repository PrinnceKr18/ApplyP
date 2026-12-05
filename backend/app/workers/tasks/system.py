"""Operational tasks."""

from datetime import UTC, datetime

from app.workers.celery_app import celery_app


@celery_app.task(name="system.ping")
def ping() -> dict[str, str]:
    """Round-trip check that a worker is consuming the queue."""
    return {"status": "pong", "worker_time": datetime.now(UTC).isoformat()}
