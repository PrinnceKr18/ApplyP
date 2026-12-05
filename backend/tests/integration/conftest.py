"""Integration fixtures: real Postgres + Redis from docker compose.

The schema must be migrated first (`alembic upgrade head`). Each test starts from empty tables
and an empty Redis rate-limit namespace.
"""

from collections.abc import AsyncIterator

import httpx2 as httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import close_redis, get_redis
from app.db.models import Base
from app.db.session import dispose_engine, get_session_factory
from app.main import create_app

pytestmark = pytest.mark.integration

# A fixed, test-only master key (never used outside tests).
TEST_MASTER_KEY = "dGVzdC1vbmx5LW1hc3Rlci1rZXktMzItYnl0ZXMhISE="


@pytest.fixture(autouse=True)
async def _clean_state(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setenv("APPLYP_LOG_JSON", "false")
    monkeypatch.setenv("APPLYP_LOGIN_MAX_FAILURES_PER_EMAIL", "3")
    monkeypatch.setenv("APPLYP_ENCRYPTION_KEY", TEST_MASTER_KEY)
    get_settings.cache_clear()
    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    async with get_session_factory()() as s:
        await s.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await s.commit()
    redis = get_redis()
    keys = [k async for k in redis.scan_iter("rl:*")]
    if keys:
        await redis.delete(*keys)
    yield
    # Engines and clients are bound to this test's event loop.
    await dispose_engine()
    await close_redis()
    get_settings.cache_clear()


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as s:
        yield s
