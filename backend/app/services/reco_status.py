"""Progress of a user's recommendation refresh, kept in Redis for a day."""

import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis

from app.schemas.matching import RefreshStatus

TTL_S = 24 * 60 * 60


def _key(user_id: uuid.UUID) -> str:
    return f"reco:{user_id}"


async def get_status(redis: Redis, user_id: uuid.UUID) -> RefreshStatus:
    raw = await redis.get(_key(user_id))
    return RefreshStatus.model_validate_json(raw) if raw else RefreshStatus(status="idle")


async def set_status(redis: Redis, user_id: uuid.UUID, status: RefreshStatus) -> None:
    await redis.set(_key(user_id), status.model_dump_json(), ex=TTL_S)


async def claim(redis: Redis, user_id: uuid.UUID) -> bool:
    """Mark a refresh as queued unless one is already queued or running."""
    current = await get_status(redis, user_id)
    if current.status in ("queued", "running"):
        return False
    await set_status(redis, user_id, RefreshStatus(status="queued"))
    return True


def finished(status: str, total: int, done: int, message: str | None) -> RefreshStatus:
    return RefreshStatus(
        status=status,
        total=total,
        done=done,
        message=message,
        finished_at=datetime.now(UTC),
    )


__all__ = ["claim", "finished", "get_status", "set_status"]
