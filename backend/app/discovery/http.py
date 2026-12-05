"""The only way discovery code talks to the internet.

Every request:
- checks the host's robots.txt (RFC 9309: a 4xx means no rules, a 5xx or no answer means
  stay away), cached in Redis for a day;
- waits its turn: at most one request per host per interval, shared by all workers, where the
  interval is the larger of the source's rate limit and the host's Crawl-delay;
- identifies itself with an honest User-Agent;
- retries 429 and 5xx with exponential backoff, honouring Retry-After (capped).
"""

import asyncio
import json
import random
from typing import Any
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

ROBOTS_TTL_S = 24 * 60 * 60
MAX_RETRY_AFTER_S = 60.0
ROBOTS_AGENT = "ApplyP"


class FetchError(Exception):
    """A fetch failed. ``message`` is safe to show in the sources screen."""


class RobotsDisallowedError(FetchError):
    pass


class NotFoundError(FetchError):
    pass


class PoliteClient:
    def __init__(
        self,
        redis: Redis,
        *,
        min_interval_s: float = 2.0,
        transport: httpx.AsyncBaseTransport | None = None,
        max_attempts: int = 4,
        backoff_base_s: float = 1.0,
    ) -> None:
        s = get_settings()
        self._redis = redis
        self._min_interval = min_interval_s
        self._max_attempts = max_attempts
        self._backoff = backoff_base_s
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=s.http_timeout_s,
            headers={"User-Agent": s.http_user_agent, "Accept": "application/json"},
            follow_redirects=True,
            max_redirects=3,
        )
        self._robots: dict[str, tuple[RobotFileParser | None, float]] = {}

    async def __aenter__(self) -> "PoliteClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    # ----- robots.txt -----

    async def _robots_for(self, origin: str) -> tuple[RobotFileParser | None, float]:
        """(parser or None for 'disallow all', crawl delay)."""
        if origin in self._robots:
            return self._robots[origin]
        key = f"robots:{origin}"
        cached = await self._redis.get(key)
        if cached is not None:
            entry = json.loads(cached)
        else:
            entry = await self._download_robots(origin)
            await self._redis.set(key, json.dumps(entry), ex=ROBOTS_TTL_S)
        parser: RobotFileParser | None = None
        delay = 0.0
        if entry["mode"] == "rules":
            parser = RobotFileParser()
            parser.parse(entry["text"].splitlines())
            delay = float(parser.crawl_delay(ROBOTS_AGENT) or 0)
        elif entry["mode"] == "allow_all":
            parser = RobotFileParser()
            parser.parse([])
        self._robots[origin] = (parser, delay)
        return parser, delay

    async def _download_robots(self, origin: str) -> dict[str, str]:
        await self._wait_turn(origin, self._min_interval)
        try:
            r = await self._client.get(f"{origin}/robots.txt", headers={"Accept": "text/plain"})
        except httpx.HTTPError:
            return {"mode": "disallow_all", "text": ""}
        if r.status_code >= 500:
            return {"mode": "disallow_all", "text": ""}
        if r.status_code >= 400:
            return {"mode": "allow_all", "text": ""}
        return {"mode": "rules", "text": r.text[:500_000]}

    # ----- pacing -----

    async def _wait_turn(self, origin: str, interval_s: float) -> None:
        """Take this host's single slot for ``interval_s``; wait while another request holds it."""
        key = f"throttle:{origin}"
        ms = max(1, int(interval_s * 1000))
        while not await self._redis.set(key, "1", nx=True, px=ms):
            ttl = await self._redis.pttl(key)
            await asyncio.sleep(max(ttl, 50) / 1000)

    # ----- requests -----

    async def get_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any:
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise FetchError("Only https URLs are fetched")
        origin = f"{parts.scheme}://{parts.netloc}"
        robots, crawl_delay = await self._robots_for(origin)
        if robots is None or not robots.can_fetch(ROBOTS_AGENT, url):
            raise RobotsDisallowedError(
                f"{parts.netloc} does not allow automated access to this URL"
            )
        interval = max(self._min_interval, crawl_delay)

        for attempt in range(1, self._max_attempts + 1):
            await self._wait_turn(origin, interval)
            try:
                r = await self._client.get(url, params=params)
            except httpx.HTTPError as exc:
                if attempt == self._max_attempts:
                    raise FetchError(
                        f"Could not reach {parts.netloc}: {type(exc).__name__}"
                    ) from exc
                await self._sleep_backoff(attempt, None)
                continue
            if r.status_code == 404:
                raise NotFoundError(f"{parts.netloc} returned 404 Not Found")
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self._max_attempts:
                    raise FetchError(f"{parts.netloc} returned HTTP {r.status_code}")
                log.info("discovery.http.retry", host=parts.netloc, status=r.status_code)
                await self._sleep_backoff(attempt, r.headers.get("Retry-After"))
                continue
            if r.status_code >= 400:
                raise FetchError(f"{parts.netloc} returned HTTP {r.status_code}")
            try:
                return r.json()
            except ValueError as exc:
                raise FetchError(f"{parts.netloc} did not return JSON") from exc
        raise FetchError("unreachable")  # pragma: no cover

    async def _sleep_backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = self._backoff * (2 ** (attempt - 1)) + random.uniform(0, self._backoff)  # noqa: S311
        if retry_after and retry_after.isdigit():
            delay = max(delay, float(retry_after))
        await asyncio.sleep(min(delay, MAX_RETRY_AFTER_S))
