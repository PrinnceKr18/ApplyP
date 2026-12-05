"""Liveness and readiness probes.

/health  — the process is up (no dependencies checked).
/ready   — Postgres (with the pgvector extension) and Redis are reachable. Returns 503 otherwise,
           reporting each dependency's real status; it never reports success it did not observe.
"""

import asyncio
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import get_engine

router = APIRouter(tags=["health"])
log = get_logger(__name__)

CHECK_TIMEOUT_S = 3.0


class DependencyStatus(BaseModel):
    ok: bool
    detail: str


class ReadinessReport(BaseModel):
    status: Literal["ready", "not_ready"]
    database: DependencyStatus
    redis: DependencyStatus


class HealthReport(BaseModel):
    status: Literal["ok"]
    app: str


async def check_database() -> DependencyStatus:
    try:
        async with asyncio.timeout(CHECK_TIMEOUT_S):
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
                has_vector = (
                    await conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
                ).scalar()
        if not has_vector:
            return DependencyStatus(
                ok=False,
                detail="connected, but pgvector extension missing (run: alembic upgrade head)",
            )
        return DependencyStatus(ok=True, detail="connected, pgvector installed")
    except Exception as exc:  # noqa: BLE001 — report any failure as not ready
        log.warning("readiness.database_failed", error_type=type(exc).__name__)
        return DependencyStatus(ok=False, detail=f"unreachable ({type(exc).__name__})")


async def check_redis() -> DependencyStatus:
    client: Redis = Redis.from_url(str(get_settings().redis_url))
    try:
        async with asyncio.timeout(CHECK_TIMEOUT_S):
            await client.ping()
        return DependencyStatus(ok=True, detail="connected")
    except Exception as exc:  # noqa: BLE001
        log.warning("readiness.redis_failed", error_type=type(exc).__name__)
        return DependencyStatus(ok=False, detail=f"unreachable ({type(exc).__name__})")
    finally:
        await client.aclose()


@router.get("/health", response_model=HealthReport)
async def health() -> HealthReport:
    return HealthReport(status="ok", app=get_settings().app_name)


@router.get("/ready", response_model=ReadinessReport)
async def ready(response: Response) -> ReadinessReport:
    database, redis = await asyncio.gather(check_database(), check_redis())
    is_ready = database.ok and redis.ok
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessReport(
        status="ready" if is_ready else "not_ready", database=database, redis=redis
    )
