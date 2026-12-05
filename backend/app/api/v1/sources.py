"""Job sources and discovery runs. Anyone signed in can view them; only admins change them."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import AdminAuth, Auth, DbSession
from app.discovery.connectors.base import ConfigError
from app.schemas.jobs import ConnectorOut, RunOut, SourceCreate, SourceOut, SourceUpdate
from app.services import audit
from app.services import discovery as discovery_service
from app.services import sources as sources_service

router = APIRouter(tags=["sources"])

RunDispatcher = Callable[[uuid.UUID], None]


def get_run_dispatcher() -> RunDispatcher:
    def dispatch(run_id: uuid.UUID) -> None:
        from app.workers.celery_app import celery_app

        celery_app.send_task("discovery.run_source", args=[str(run_id)])

    return dispatch


@router.get("/connectors", response_model=list[ConnectorOut])
async def list_connectors(ctx: Auth) -> list[ConnectorOut]:
    return sources_service.list_connectors()


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(ctx: Auth, db: DbSession) -> list[SourceOut]:
    return await sources_service.list_sources(db)


@router.post("/sources", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
async def create_source(body: SourceCreate, ctx: AdminAuth, db: DbSession) -> SourceOut:
    try:
        source = await sources_service.create_source(db, body)
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except sources_service.DuplicateSourceError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This source already exists") from exc
    await audit.record(
        db,
        action="source.created",
        user_id=ctx.user.id,
        entity_type="job_source",
        entity_id=str(source.id),
        details={"key": source.key},
    )
    await db.commit()
    return SourceOut.model_validate(source)


@router.patch("/sources/{source_id}", response_model=SourceOut)
async def update_source(
    source_id: uuid.UUID, body: SourceUpdate, ctx: AdminAuth, db: DbSession
) -> SourceOut:
    try:
        source = await sources_service.update_source(db, source_id, body)
    except sources_service.SourceNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found") from exc
    await audit.record(
        db,
        action="source.updated",
        user_id=ctx.user.id,
        entity_type="job_source",
        entity_id=str(source.id),
        details=body.model_dump(exclude_none=True),
    )
    await db.commit()
    return SourceOut.model_validate(source)


@router.post(
    "/sources/{source_id}/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED
)
async def run_source(
    source_id: uuid.UUID,
    ctx: AdminAuth,
    db: DbSession,
    dispatch: Annotated[RunDispatcher, Depends(get_run_dispatcher)],
) -> RunOut:
    try:
        source = await sources_service.get_source(db, source_id)
    except sources_service.SourceNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found") from exc
    try:
        run = await discovery_service.start_run(db, source, trigger="manual", user_id=ctx.user.id)
    except discovery_service.RunInProgressError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This source is already being checked"
        ) from exc
    dispatch(run.id)
    return RunOut.model_validate(run)


@router.get("/discovery/runs", response_model=list[RunOut])
async def list_runs(
    ctx: Auth,
    db: DbSession,
    source_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RunOut]:
    runs = await sources_service.recent_runs(db, source_id, limit)
    return [RunOut.model_validate(r) for r in runs]
