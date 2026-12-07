"""Writing tailored resumes and cover letters in the background."""

import asyncio
import uuid

from app.core.redis import close_redis
from app.db.session import dispose_engine, get_session_factory
from app.llm.gateway import build_gateway
from app.services import generated
from app.workers.celery_app import celery_app


async def _generate(doc_id: uuid.UUID) -> None:
    try:
        async with get_session_factory()() as db:
            gateway = build_gateway()
            await generated.generate(db, doc_id, gateway if gateway.providers else None)
    finally:
        await dispose_engine()
        await close_redis()


@celery_app.task(name="documents.generate", max_retries=0)
def generate(doc_id: str) -> None:
    asyncio.run(_generate(uuid.UUID(doc_id)))
