"""Fixed-window failure counters in Redis (used to slow down password guessing)."""

import hashlib
from typing import Protocol

from redis.asyncio import Redis


class FailureLimiter(Protocol):
    async def is_blocked(self, key: str) -> bool: ...
    async def register_failure(self, key: str) -> None: ...
    async def reset(self, key: str) -> None: ...


class RedisFailureLimiter:
    def __init__(self, redis: Redis, *, namespace: str, max_failures: int, window_s: int) -> None:
        self._redis = redis
        self._namespace = namespace
        self._max = max_failures
        self._window = window_s

    def _key(self, key: str) -> str:
        # Keys are hashed so emails/IPs are not stored in Redis in clear text.
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        return f"rl:{self._namespace}:{digest}"

    async def is_blocked(self, key: str) -> bool:
        value = await self._redis.get(self._key(key))
        return value is not None and int(value) >= self._max

    async def register_failure(self, key: str) -> None:
        k = self._key(key)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(k)
            pipe.expire(k, self._window, nx=True)
            await pipe.execute()

    async def reset(self, key: str) -> None:
        await self._redis.delete(self._key(key))
