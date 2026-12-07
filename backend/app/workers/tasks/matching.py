"""Matching tasks: embed jobs and profiles, and refresh a user's recommendations."""

import asyncio
import uuid

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.redis import close_redis, get_redis
from app.db.session import dispose_engine, get_session_factory
from app.llm.gateway import build_gateway
from app.matching.embeddings import (
    embed_missing_jobs,
    embed_query,
    embed_user_facts,
    get_embedder,
)
from app.schemas.matching import RefreshStatus
from app.services import matching as matching_service
from app.services.reco_status import finished, set_status
from app.workers.celery_app import celery_app

log = get_logger(__name__)


async def _cleanup() -> None:
    await dispose_engine()
    await close_redis()


EMBED_LOCK = "lock:embed_jobs"
# Short, and renewed after every 500 jobs, so a killed worker blocks embedding only briefly.
EMBED_LOCK_TTL_S = 600


async def _embed_jobs() -> int:
    """Embed jobs that have no vector yet. Discovery runs and the beat schedule can queue this
    several times at once; one copy runs and the others return at once."""
    redis = get_redis()
    try:
        if not await redis.set(EMBED_LOCK, "1", nx=True, ex=EMBED_LOCK_TTL_S):
            return 0
        try:
            total = 0
            async with get_session_factory()() as db:
                while n := await embed_missing_jobs(db, get_embedder(), limit=500):
                    total += n
                    await redis.expire(EMBED_LOCK, EMBED_LOCK_TTL_S)
            return total
        finally:
            await redis.delete(EMBED_LOCK)
    finally:
        await _cleanup()


async def _embed_profile(user_id: uuid.UUID) -> int:
    try:
        async with get_session_factory()() as db:
            return await embed_user_facts(db, user_id, get_embedder())
    finally:
        await _cleanup()


async def _refresh(user_id: uuid.UUID) -> None:
    redis = get_redis()
    s = get_settings()
    try:
        await set_status(redis, user_id, RefreshStatus(status="running"))
        async with get_session_factory()() as db:
            embedder = get_embedder()
            await embed_user_facts(db, user_id, embedder)
            await embed_missing_jobs(db, embedder)
            try:
                profile, _ = await matching_service.load_profile(db, user_id)
                query_vec = await embed_query(embedder, matching_service.profile_query(profile))
            except matching_service.NoProfileError:
                query_vec = None

            async def progress(done: int, total: int) -> None:
                await set_status(
                    redis, user_id, RefreshStatus(status="running", done=done, total=total)
                )

            try:
                stats = await matching_service.refresh_recommendations(
                    db,
                    user_id,
                    build_gateway(),
                    limit=s.recommendation_candidates,
                    llm_budget=s.llm_extractions_per_refresh,
                    query_vec=query_vec,
                    progress=progress,
                )
            except matching_service.NoProfileError:
                await set_status(
                    redis, user_id, finished("failed", 0, 0, "Create your profile first.")
                )
                return
            await matching_service.drop_stale(db, user_id)
        message = None
        if stats["scored"] == 0:
            message = (
                "No open jobs match your location, work-mode and job-type preferences yet. "
                "Widen your preferences or wait for the next discovery run."
            )
        await set_status(
            redis, user_id, finished("done", stats["scored"], stats["scored"], message)
        )
        log.info("matching.refresh.done", user_id=str(user_id), **stats)
    except Exception:
        log.exception("matching.refresh.failed", user_id=str(user_id))
        await set_status(
            redis, user_id, finished("failed", 0, 0, "Something went wrong. Try again later.")
        )
    finally:
        await _cleanup()


@celery_app.task(name="matching.embed_jobs", max_retries=0)
def embed_jobs() -> int:
    n = asyncio.run(_embed_jobs())
    log.info("matching.embed_jobs", embedded=n)
    return n


@celery_app.task(name="matching.embed_profile", max_retries=0)
def embed_profile(user_id: str) -> int:
    return asyncio.run(_embed_profile(uuid.UUID(user_id)))


@celery_app.task(name="matching.refresh", acks_late=True, max_retries=0)
def refresh(user_id: str) -> None:
    asyncio.run(_refresh(uuid.UUID(user_id)))
