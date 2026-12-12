"""Your account's data and safety record (M8): export, deletion, signing out everywhere, and
your entries in the audit log."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select

from app.api.deps import Auth, DbSession
from app.api.v1.auth import _clear_session_cookies
from app.core.rate_limit import RedisFailureLimiter
from app.core.redis import get_redis
from app.db.models.audit import AuditLog
from app.schemas.tracking import (
    AuditEntryOut,
    AuditOut,
    ChainOut,
    DeleteAccountIn,
    PasswordIn,
)
from app.services import account, audit
from app.services.auth import revoke_all_sessions

router = APIRouter(tags=["account"])


def get_password_limiter() -> RedisFailureLimiter:
    """Wrong passwords on export / delete: a few per hour, then wait."""
    return RedisFailureLimiter(get_redis(), namespace="account-password", max_failures=5,
                               window_s=3600)  # fmt: skip


def get_export_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(get_redis(), namespace="export", max_failures=10, window_s=3600)


Limiter = Annotated[RedisFailureLimiter, Depends(get_password_limiter)]


async def _check(limiter: RedisFailureLimiter, ctx: Auth, password: str) -> None:
    key = str(ctx.user.id)
    if await limiter.is_blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts; try later")
    try:
        account.check_password(ctx.user, password)
    except account.WrongPasswordError as exc:
        await limiter.register_failure(key)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wrong password") from exc


@router.post("/me/export")
async def export(
    body: PasswordIn,
    ctx: Auth,
    db: DbSession,
    limiter: Limiter,
    exports: Annotated[RedisFailureLimiter, Depends(get_export_limiter)],
) -> Response:
    """Everything ApplyP holds about you, decrypted, as a ZIP of JSON files and your uploads."""
    await _check(limiter, ctx, body.password)
    if await exports.is_blocked(str(ctx.user.id)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many exports this hour")
    await exports.register_failure(str(ctx.user.id))
    data = await account.export_zip(db, ctx.user)
    name = f"applyp-export-{datetime.now(UTC):%Y-%m-%d}.zip"
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"',
                 "Cache-Control": "no-store"},
    )  # fmt: skip


@router.post("/me/delete", status_code=204)
async def delete_account(
    body: DeleteAccountIn, ctx: Auth, db: DbSession, limiter: Limiter, response: Response
) -> Response:
    """Delete your account and all its data, including uploaded files. This can't be undone."""
    await _check(limiter, ctx, body.password)
    await account.delete_account(db, ctx.user)
    response.status_code = 204
    _clear_session_cookies(response)
    return response


@router.post("/me/sign-out-everywhere", status_code=204)
async def sign_out_everywhere(ctx: Auth, db: DbSession, response: Response) -> Response:
    """End every session of this account, this one included."""
    await revoke_all_sessions(db, ctx.user.id)
    await audit.record(db, action="auth.sign_out_everywhere", user_id=ctx.user.id)
    await db.commit()
    response.status_code = 204
    _clear_session_cookies(response)
    return response


@router.get("/audit", response_model=AuditOut)
async def my_audit(
    ctx: Auth,
    db: DbSession,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditOut:
    """Your entries in the audit log, newest first (details are redacted when written)."""
    q = select(AuditLog).where(AuditLog.user_id == ctx.user.id)
    if before is not None:
        q = q.where(AuditLog.seq < before)
    rows = list((await db.execute(q.order_by(AuditLog.seq.desc()).limit(limit + 1))).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditOut(
        entries=[
            AuditEntryOut(
                seq=r.seq,
                at=r.ts,
                actor=r.actor,
                action=r.action,
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                details=r.details,
            )
            for r in rows
        ],  # fmt: skip
        next_before=rows[-1].seq if more and rows else None,
    )


@router.post("/audit/verify", response_model=ChainOut)
async def verify(ctx: Auth, db: DbSession) -> ChainOut:
    """Recompute the whole audit log's hash chain: any edited or removed entry breaks it."""
    report = await audit.verify_chain(db)
    return ChainOut(ok=report.ok, checked=report.checked, first_bad_seq=report.first_bad_seq)
