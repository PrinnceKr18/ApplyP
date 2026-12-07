"""Integration fixtures: real Postgres + Redis from docker compose.

The schema must be migrated first (`alembic upgrade head`). Each test starts from empty tables
and an empty Redis rate-limit namespace.
"""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx2 as httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.redis import close_redis, get_redis
from app.db.models import Base
from app.db.session import dispose_engine, get_session_factory
from app.main import create_app

# Integration tests empty every table, so they get their own database (<name>_test) and Redis
# database (15), never the development data. Set before any engine or client is created.
_dev = Settings()
_dev_db = make_url(str(_dev.database_url))
TEST_DATABASE_URL = _dev_db.set(database=f"{_dev_db.database}_test")
os.environ["APPLYP_DATABASE_URL"] = TEST_DATABASE_URL.render_as_string(hide_password=False)
os.environ["APPLYP_REDIS_URL"] = str(_dev.redis_url).rsplit("/", 1)[0] + "/15"
get_settings.cache_clear()

pytestmark = pytest.mark.integration

# A fixed, test-only master key (never used outside tests).
TEST_MASTER_KEY = "dGVzdC1vbmx5LW1hc3Rlci1rZXktMzItYnl0ZXMhISE="


@pytest.fixture(scope="session", autouse=True)
def _test_database() -> Iterator[None]:
    """Create the test database if needed and migrate it to the latest schema."""
    admin = _dev_db.set(drivername="postgresql", database=_dev_db.database)
    with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DATABASE_URL.database,)
        ).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{TEST_DATABASE_URL.database}"')
    cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).parents[2] / "alembic"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
async def _clean_state(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    # Never enqueue real background tasks from tests (the broker is the dev Redis).
    from app.workers.celery_app import celery_app

    monkeypatch.setattr(celery_app, "send_task", lambda *a, **k: None)
    monkeypatch.setenv("APPLYP_LOG_JSON", "false")
    monkeypatch.setenv("APPLYP_LOGIN_MAX_FAILURES_PER_EMAIL", "3")
    monkeypatch.setenv("APPLYP_ENCRYPTION_KEY", TEST_MASTER_KEY)
    get_settings.cache_clear()
    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    async with get_session_factory()() as s:
        await s.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await s.commit()
    redis = get_redis()
    keys = [k for pattern in ("rl:*", "reco:*") async for k in redis.scan_iter(pattern)]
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
