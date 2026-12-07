"""Discovery tasks: run one source, and (every 15 minutes, via beat) queue the sources due."""

import asyncio
import uuid

from app.core.logging import get_logger
from app.core.redis import close_redis, get_redis
from app.db.session import dispose_engine, get_session_factory
from app.services.discovery import default_client_factory, execute_run, schedule_due
from app.workers.celery_app import celery_app

log = get_logger(__name__)


async def _run(run_id: uuid.UUID) -> None:
    try:
        async with get_session_factory()() as db:
            await execute_run(db, run_id, default_client_factory(get_redis()))
    finally:
        await dispose_engine()
        await close_redis()


async def _schedule() -> list[uuid.UUID]:
    try:
        async with get_session_factory()() as db:
            return await schedule_due(db)
    finally:
        await dispose_engine()
        await close_redis()


@celery_app.task(name="discovery.run_source", acks_late=True, max_retries=0)
def run_source(run_id: str) -> None:
    asyncio.run(_run(uuid.UUID(run_id)))
    # New or changed jobs need embeddings before they can be matched.
    celery_app.send_task("matching.embed_jobs")


@celery_app.task(name="discovery.schedule_due", max_retries=0)
def schedule_due_sources() -> int:
    run_ids = asyncio.run(_schedule())
    for run_id in run_ids:
        celery_app.send_task("discovery.run_source", args=[str(run_id)])
    log.info("discovery.scheduled", runs=len(run_ids))
    return len(run_ids)
