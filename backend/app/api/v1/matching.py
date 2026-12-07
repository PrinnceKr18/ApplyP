"""Job-fit scores, recommendations and skill gaps."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import Auth, DbSession, Dispatch
from app.core.rate_limit import RedisFailureLimiter
from app.core.redis import get_redis
from app.llm.gateway import LLMGateway, build_gateway
from app.schemas.matching import GapsOut, MatchOut, RecommendationPage, RefreshStatus
from app.services import matching as matching_service
from app.services import reco_status
from app.services.jobs import JobNotFoundError

router = APIRouter(tags=["matching"])

NO_PROFILE = "Create your profile first: matching compares jobs with it."


def get_gateway() -> LLMGateway | None:
    return build_gateway()


def get_refresh_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(get_redis(), namespace="reco-refresh", max_failures=6, window_s=3600)


def get_explain_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(get_redis(), namespace="explain", max_failures=30, window_s=3600)


@router.get("/jobs/{job_id}/match", response_model=MatchOut)
async def job_match(
    job_id: uuid.UUID,
    ctx: Auth,
    db: DbSession,
    gateway: Annotated[LLMGateway | None, Depends(get_gateway)],
    limiter: Annotated[RedisFailureLimiter, Depends(get_explain_limiter)],
    explain: bool = False,
) -> MatchOut:
    """Your fit for one job. Computed on first view (this may take a few seconds while the
    job's requirements are read). ``explain=true`` asks the AI to explain the score."""
    if explain:
        key = str(ctx.user.id)
        if await limiter.is_blocked(key):
            explain = False
        else:
            await limiter.register_failure(key)
    try:
        return await matching_service.get_match(db, ctx.user.id, job_id, gateway, explain=explain)
    except JobNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found") from exc
    except matching_service.NoProfileError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_PROFILE) from exc


@router.get("/recommendations", response_model=RecommendationPage)
async def recommendations(
    ctx: Auth,
    db: DbSession,
    page: Annotated[int, Query(ge=1, le=100)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    include_poor: bool = False,
) -> RecommendationPage:
    items, total, needs_refresh = await matching_service.list_recommendations(
        db, ctx.user.id, page=page, page_size=page_size, include_poor=include_poor
    )
    return RecommendationPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        refresh=await reco_status.get_status(get_redis(), ctx.user.id),
        needs_refresh=needs_refresh,
    )


@router.post(
    "/recommendations/refresh",
    response_model=RefreshStatus,
    status_code=status.HTTP_202_ACCEPTED,
)
async def refresh_recommendations(
    ctx: Auth,
    db: DbSession,
    dispatch: Dispatch,
    limiter: Annotated[RedisFailureLimiter, Depends(get_refresh_limiter)],
) -> RefreshStatus:
    """Find and score the jobs that fit your profile best. Runs in the background."""
    try:
        await matching_service.load_profile(db, ctx.user.id)
    except matching_service.NoProfileError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_PROFILE) from exc
    redis = get_redis()
    key = str(ctx.user.id)
    if await limiter.is_blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many refreshes this hour")
    if await reco_status.claim(redis, ctx.user.id):
        await limiter.register_failure(key)
        dispatch("matching.refresh", ctx.user.id)
    return await reco_status.get_status(redis, ctx.user.id)


@router.get("/profile/gaps", response_model=GapsOut)
async def profile_gaps(ctx: Auth, db: DbSession) -> GapsOut:
    """Skills your best-matching jobs ask for that your profile doesn't show."""
    try:
        return await matching_service.skill_gaps(db, ctx.user.id)
    except matching_service.NoProfileError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_PROFILE) from exc
