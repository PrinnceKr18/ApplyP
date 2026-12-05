"""Document-processing tasks."""

import asyncio
import uuid

from app.core.logging import get_logger
from app.core.redis import close_redis
from app.db.session import dispose_engine, get_session_factory
from app.llm.gateway import build_gateway
from app.services.resume import parse_draft
from app.workers.celery_app import celery_app

log = get_logger(__name__)


async def _parse(draft_id: uuid.UUID) -> None:
    try:
        async with get_session_factory()() as db:
            await parse_draft(db, draft_id, build_gateway())
    finally:
        # Each task runs in a fresh event loop; pooled connections must not outlive it.
        await dispose_engine()
        await close_redis()


@celery_app.task(name="documents.parse_resume", acks_late=True, max_retries=0)
def parse_resume(draft_id: str) -> None:
    log.info("task.parse_resume.start", draft_id=draft_id)
    asyncio.run(_parse(uuid.UUID(draft_id)))
    log.info("task.parse_resume.done", draft_id=draft_id)
