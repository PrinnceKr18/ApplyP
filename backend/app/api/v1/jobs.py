"""Searching discovered jobs and importing jobs found elsewhere."""

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import Auth, DbSession
from app.core.config import get_settings
from app.core.rate_limit import RedisFailureLimiter
from app.core.redis import get_redis
from app.discovery.http import FetchError, NotFoundError, PoliteClient, RobotsDisallowedError
from app.discovery.import_url import ImportUrlError
from app.schemas.jobs import (
    EmploymentType,
    JobDetail,
    JobImportRequest,
    JobImportResult,
    JobPage,
    RemoteType,
)
from app.services import jobs as jobs_service

router = APIRouter(tags=["jobs"])


async def get_import_client() -> AsyncIterator[PoliteClient]:
    async with PoliteClient(get_redis(), min_interval_s=1.0, max_attempts=2) as client:
        yield client


def get_import_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(
        get_redis(),
        namespace="job-import",
        max_failures=get_settings().job_imports_per_hour,
        window_s=3600,
    )


@router.get("/jobs", response_model=JobPage)
async def search_jobs(
    ctx: Auth,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=200)] = None,
    location: Annotated[str | None, Query(max_length=100)] = None,
    remote: Annotated[list[RemoteType] | None, Query()] = None,
    employment: Annotated[list[EmploymentType] | None, Query()] = None,
    posted_within_days: Annotated[int | None, Query(ge=1, le=365)] = None,
    max_experience_years: Annotated[int | None, Query(ge=0, le=40)] = None,
    company: Annotated[str | None, Query(max_length=200)] = None,
    include_closed: bool = False,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> JobPage:
    query = jobs_service.SearchQuery(
        q=q or None,
        location=location or None,
        remote_types=list(remote) if remote else None,
        employment_types=list(employment) if employment else None,
        posted_within_days=posted_within_days,
        max_experience_years=max_experience_years,
        company=company or None,
        include_closed=include_closed,
        page=page,
        page_size=page_size,
    )
    items, total = await jobs_service.search(db, ctx.user.id, query)
    return JobPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/jobs/{job_id}", response_model=JobDetail)
async def get_job(job_id: uuid.UUID, ctx: Auth, db: DbSession) -> JobDetail:
    try:
        return await jobs_service.get_job(db, ctx.user.id, job_id)
    except jobs_service.JobNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found") from exc


@router.post("/jobs/import", response_model=JobImportResult)
async def import_job(
    body: JobImportRequest,
    ctx: Auth,
    db: DbSession,
    client: Annotated[PoliteClient, Depends(get_import_client)],
    limiter: Annotated[RedisFailureLimiter, Depends(get_import_limiter)],
) -> JobImportResult:
    key = str(ctx.user.id)
    if await limiter.is_blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many imports this hour")
    await limiter.register_failure(key)  # counts every attempt
    try:
        job_id, created = await jobs_service.import_job(db, ctx.user.id, body, client)
    except ImportUrlError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That job could not be found. It may have closed."
        ) from exc
    except RobotsDisallowedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except (FetchError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Could not read that job link: {exc}"
        ) from exc
    job = await jobs_service.get_job(db, ctx.user.id, job_id)
    return JobImportResult(job=job, created=created)
