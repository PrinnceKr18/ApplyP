"""Resume upload and the review/confirm flow for parsed drafts."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status

from app.api.deps import Auth, DbSession, Dispatch, reindex_profile
from app.core.config import get_settings
from app.core.rate_limit import RedisFailureLimiter
from app.core.redis import get_redis
from app.schemas.profile import ProfileOut
from app.schemas.resume import DocumentOut, DraftConfirmRequest, DraftOut, UploadAccepted
from app.services import profile as profile_service
from app.services import resume as resume_service
from app.services.resume_text import UnsupportedFileError

router = APIRouter(tags=["documents"])

ParseDispatcher = Callable[[uuid.UUID], None]


def get_parse_dispatcher() -> ParseDispatcher:
    def dispatch(draft_id: uuid.UUID) -> None:
        from app.workers.celery_app import celery_app

        celery_app.send_task("documents.parse_resume", args=[str(draft_id)])

    return dispatch


def get_parse_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(
        get_redis(),
        namespace="resume-parse",
        max_failures=get_settings().resume_parses_per_hour,
        window_s=3600,
    )


@router.post(
    "/documents/resume", status_code=status.HTTP_202_ACCEPTED, response_model=UploadAccepted
)
async def upload_resume(
    file: UploadFile,
    ctx: Auth,
    db: DbSession,
    dispatch: Annotated[ParseDispatcher, Depends(get_parse_dispatcher)],
    limiter: Annotated[RedisFailureLimiter, Depends(get_parse_limiter)],
) -> UploadAccepted:
    limit_key = str(ctx.user.id)
    if await limiter.is_blocked(limit_key):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many resume uploads this hour. Try later."
        )
    max_bytes = get_settings().max_upload_bytes
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"File is larger than {max_bytes // 1_048_576} MB"
        )
    try:
        upload = await resume_service.upload_resume(db, ctx.user, filename=file.filename, data=data)
    except UnsupportedFileError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    await limiter.register_failure(limit_key)  # counts uploads, not failures
    dispatch(upload.draft.id)
    return UploadAccepted(document_id=upload.document.id, draft_id=upload.draft.id, status="queued")


@router.get("/documents", response_model=list[DocumentOut])
async def list_documents(ctx: Auth, db: DbSession) -> list[DocumentOut]:
    return [
        DocumentOut.model_validate(d) for d in await resume_service.list_documents(db, ctx.user)
    ]


@router.get("/profile/drafts/{draft_id}", response_model=DraftOut)
async def get_draft(draft_id: uuid.UUID, ctx: Auth, db: DbSession) -> DraftOut:
    try:
        return await resume_service.get_draft(db, ctx.user, draft_id)
    except resume_service.DraftNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found") from exc


@router.post("/profile/drafts/{draft_id}/confirm", response_model=ProfileOut)
async def confirm_draft(
    draft_id: uuid.UUID, body: DraftConfirmRequest, ctx: Auth, db: DbSession, dispatch: Dispatch
) -> ProfileOut:
    try:
        saved = await resume_service.confirm_draft(
            db,
            ctx.user,
            draft_id,
            profile=body.profile,
            expected_revision=body.expected_revision,
            accept_unverified=body.accept_unverified,
        )
    except resume_service.DraftNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Draft not found") from exc
    except resume_service.DraftNotReadyError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Draft is {exc.status}, not ready to confirm"
        ) from exc
    except resume_service.UnverifiedValuesError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {
                "message": "Some values are not in your resume. Fix them, or accept each one.",
                "unverified": [v.model_dump() for v in exc.values],
            },
        ) from exc
    except profile_service.RevisionConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Profile was changed elsewhere (current revision {exc.current}). Reload and retry.",
        ) from exc
    reindex_profile(dispatch, ctx.user.id)
    return saved
