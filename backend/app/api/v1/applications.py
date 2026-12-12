"""Applications prepared by the browser agent, their activity feed, and the live browser view."""

import asyncio
import contextlib
import json
import re
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

import httpx
import websockets
from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, status
from fastapi.responses import StreamingResponse
from websockets.typing import Subprotocol

from app.api.deps import SESSION_COOKIE, Auth, DbSession
from app.core.config import get_settings
from app.core.rate_limit import RedisFailureLimiter
from app.core.redis import get_redis
from app.db.models.applications import Application, FormSnapshot
from app.db.session import get_session_factory
from app.schemas.applications import (
    AgentRunOut,
    AnswersIn,
    ApplicationCreate,
    ApplicationDetail,
    ApplicationSummary,
    ApprovalOut,
    ApproveIn,
    EventOut,
    InterventionField,
    InterventionOut,
    MockJobOut,
    PracticeCreate,
    StepOut,
)
from app.services import applications as apps
from app.services import auth as auth_service
from app.services import storage, submission
from app.services.jobs import JobNotFoundError
from app.services.keyring import user_cipher
from app.services.matching import NoProfileError

router = APIRouter(tags=["applications"])

LIVE_STATES = ("filling", "waiting_human", "submitting")
# noVNC's own files, served from the browser container's websockify.
_NOVNC_PATH = re.compile(r"^(vnc\.html|vnc_lite\.html|(app|core|vendor)/[\w./-]+|package\.json)$")


def get_fill_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(get_redis(), namespace="fill", max_failures=30, window_s=3600)


def _summary(a: Application) -> ApplicationSummary:
    return ApplicationSummary(
        id=a.id,
        job_id=a.job_id,
        job_title=a.job_title,
        company=a.company,
        state=a.state,
        updated_at=a.updated_at,
    )


async def _detail(db: DbSession, ctx: Auth, app_id: uuid.UUID) -> ApplicationDetail:
    try:
        a = await apps.own(db, ctx.user.id, app_id)
    except apps.ApplicationNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found") from exc
    run = await apps.current_run(db, a)
    iv = await apps.open_intervention(db, run)
    docs = await apps.approved_documents(db, ctx.user.id, a.job_id)
    steps = await apps.snapshots(db, ctx.user, a)
    approval = await submission.latest_approval(db, a.id)
    return ApplicationDetail(
        **_summary(a).model_dump(),
        apply_url=a.apply_url,
        resume_document_id=a.resume_document_id,
        cover_letter_document_id=a.cover_letter_document_id,
        approved_documents={k: d.id for k, d in docs.items()},
        run=AgentRunOut(
            id=run.id,
            status=run.status,
            attempt=run.attempt,
            error_code=run.error_code,
            error_detail=run.error_detail,
            started_at=run.started_at,
            ended_at=run.ended_at,
        )
        if run
        else None,
        intervention=InterventionOut(
            id=iv.id,
            reason=iv.reason,
            detail=iv.detail,
            fields=[InterventionField(**f) for f in iv.fields],
            created_at=iv.created_at,
        )
        if iv
        else None,
        steps=[StepOut(**s) for s in steps],
        payload_hash=a.payload_hash,
        live_view=a.state in LIVE_STATES and run is not None and run.status != "queued",
        required_gaps=submission.required_gaps(steps) if a.state == "ready_for_review" else [],
        approval=ApprovalOut(
            id=approval.id,
            payload_hash=approval.payload_hash,
            created_at=approval.created_at,
            expires_at=approval.expires_at,
            redeemed_at=approval.redeemed_at,
            outcome=approval.outcome,
            detail=approval.detail,
        )
        if approval
        else None,
        submitted_at=a.submitted_at,
        submitted_via=a.submitted_via,
        submit_confirmed=a.submit_confirmed,
        confirmation_text=a.confirmation_text,
        deletable=apps.deletable(a),
    )


def _errors(exc: Exception) -> HTTPException:
    if isinstance(exc, apps.ApplicationNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Application not found")
    if isinstance(exc, JobNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    if isinstance(exc, NoProfileError):
        return HTTPException(status.HTTP_409_CONFLICT, "Create your profile first.")
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


_HANDLED = (apps.ApplicationNotFoundError, apps.ApplicationError, JobNotFoundError, NoProfileError)


@router.get("/applications/mock-jobs", response_model=list[MockJobOut])
async def mock_jobs(ctx: Auth) -> list[MockJobOut]:
    """Fictional jobs whose application forms are the mock sites the agent may fill."""
    return [
        MockJobOut(**{k: j[k] for k in ("id", "title", "company", "teaches")})
        for j in apps.mock_jobs()
    ]


@router.post("/applications", response_model=ApplicationDetail, status_code=201)
async def create_application(
    body: ApplicationCreate, ctx: Auth, db: DbSession
) -> ApplicationDetail:
    try:
        a = await apps.create(db, ctx.user, body.job_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, a.id)


@router.post("/applications/practice", response_model=ApplicationDetail, status_code=201)
async def practice(body: PracticeCreate, ctx: Auth, db: DbSession) -> ApplicationDetail:
    """Add a fictional mock-site job (private to you) and start an application for it."""
    try:
        a = await apps.practice(db, ctx.user, body.mock_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, a.id)


@router.get("/applications", response_model=list[ApplicationSummary])
async def list_applications(ctx: Auth, db: DbSession) -> list[ApplicationSummary]:
    return [_summary(a) for a in await apps.list_for(db, ctx.user.id)]


@router.get("/applications/{app_id}", response_model=ApplicationDetail)
async def get_application(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> ApplicationDetail:
    return await _detail(db, ctx, app_id)


@router.post("/applications/{app_id}/fill", response_model=ApplicationDetail, status_code=202)
async def fill(
    app_id: uuid.UUID,
    ctx: Auth,
    db: DbSession,
    limiter: Annotated[RedisFailureLimiter, Depends(get_fill_limiter)],
) -> ApplicationDetail:
    """Start the browser agent. It fills the form and stops before the final submit button."""
    if await limiter.is_blocked(str(ctx.user.id)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many runs this hour")
    try:
        await apps.start_fill(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    await limiter.register_failure(str(ctx.user.id))
    return await _detail(db, ctx, app_id)


@router.post("/applications/{app_id}/answers", response_model=ApplicationDetail)
async def answer_fields(
    app_id: uuid.UUID, body: AnswersIn, ctx: Auth, db: DbSession
) -> ApplicationDetail:
    """Your answers to fields the agent left for you (used for this application only)."""
    try:
        await apps.save_answers(db, ctx.user, app_id, [a.model_dump() for a in body.answers])
        if body.resume:
            await apps.resume(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, app_id)


def get_approve_limiter() -> RedisFailureLimiter:
    return RedisFailureLimiter(get_redis(), namespace="approve", max_failures=20, window_s=3600)


@router.post("/applications/{app_id}/approve", response_model=ApplicationDetail, status_code=202)
async def approve(
    app_id: uuid.UUID,
    body: ApproveIn,
    ctx: Auth,
    db: DbSession,
    limiter: Annotated[RedisFailureLimiter, Depends(get_approve_limiter)],
) -> ApplicationDetail:
    """Approve the filled form you reviewed (by its hash): the agent fills it again with exactly
    these values and submits it only if nothing changed. Valid for a few minutes, once."""
    if await limiter.is_blocked(str(ctx.user.id)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many approvals this hour")
    try:
        await submission.approve(db, ctx.user, app_id, body.payload_hash)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    await limiter.register_failure(str(ctx.user.id))
    return await _detail(db, ctx, app_id)


@router.post("/applications/{app_id}/reject", response_model=ApplicationDetail)
async def reject(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> ApplicationDetail:
    """Decide not to submit. The application is closed; nothing is sent."""
    try:
        await submission.reject(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, app_id)


@router.post("/applications/{app_id}/resume", response_model=ApplicationDetail)
async def resume(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> ApplicationDetail:
    """Continue after you dealt with what the agent paused for."""
    try:
        await apps.resume(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, app_id)


@router.post("/applications/{app_id}/cancel", response_model=ApplicationDetail)
async def cancel(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> ApplicationDetail:
    try:
        await apps.cancel(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, app_id)


@router.delete("/applications/{app_id}", status_code=204)
async def delete_application(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> None:
    try:
        await apps.withdraw(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc


@router.get("/applications/{app_id}/events", response_model=list[EventOut])
async def list_events(
    app_id: uuid.UUID, ctx: Auth, db: DbSession, after: int = 0
) -> list[EventOut]:
    try:
        a = await apps.own(db, ctx.user.id, app_id)
    except apps.ApplicationNotFoundError as exc:
        raise _errors(exc) from exc
    return [
        EventOut(
            seq=e.seq, level=e.level, message=e.message, payload=e.payload, created_at=e.created_at
        )
        for e in await apps.events(db, a, after)
    ]


@router.get("/applications/{app_id}/events/stream")
async def stream_events(
    app_id: uuid.UUID, ctx: Auth, db: DbSession, after: int = 0
) -> StreamingResponse:
    """Server-sent events: new activity lines (``event: activity``) and state changes
    (``event: state``) as they happen. Closes after 10 minutes; reconnect with ``after``."""
    try:
        await apps.own(db, ctx.user.id, app_id)
    except apps.ApplicationNotFoundError as exc:
        raise _errors(exc) from exc
    user_id = ctx.user.id
    # The request's session would otherwise hold a pooled connection for the whole stream.
    await db.close()

    async def gen() -> AsyncIterator[str]:
        last, state = after, None
        for _ in range(600):
            lines: list[str] = []
            async with get_session_factory()() as s:
                try:
                    a = await apps.own(s, user_id, app_id)
                except apps.ApplicationNotFoundError:
                    return  # deleted meanwhile
                for e in await apps.events(s, a, last):
                    last = e.seq
                    data = EventOut(seq=e.seq, level=e.level, message=e.message, payload=e.payload,
                                    created_at=e.created_at).model_dump_json()  # fmt: skip
                    lines.append(f"id: {e.seq}\nevent: activity\ndata: {data}\n\n")
                if a.state != state:
                    state = a.state
                    lines.append(f"event: state\ndata: {json.dumps({'state': state})}\n\n")
            for line in lines:
                yield line
            yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        # no-transform: proxies (the web app's included) must not compress, which buffers.
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get("/applications/{app_id}/steps/{step}/screenshot")
async def screenshot(app_id: uuid.UUID, step: int, ctx: Auth, db: DbSession) -> Response:
    from sqlalchemy import select

    try:
        a = await apps.own(db, ctx.user.id, app_id)
    except apps.ApplicationNotFoundError as exc:
        raise _errors(exc) from exc
    snap = (
        await db.execute(
            select(FormSnapshot).where(
                FormSnapshot.run_id == await apps.shown_run_id(db, a),
                FormSnapshot.step_index == step,
            )
        )
    ).scalar_one_or_none()
    if snap is None or snap.screenshot_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No screenshot")
    data = storage.get(snap.screenshot_key, snap.id, await user_cipher(db, ctx.user))
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, no-store"})


# ---------- live view (noVNC, proxied from the browser container) ----------


async def _live_allowed(db: DbSession, user_id: uuid.UUID, app_id: uuid.UUID) -> bool:
    try:
        a = await apps.own(db, user_id, app_id)
    except apps.ApplicationNotFoundError:
        return False
    run = await apps.current_run(db, a)
    return a.state in LIVE_STATES and run is not None and run.status in ("running", "waiting_human")


@router.get("/applications/{app_id}/live/{path:path}", include_in_schema=False)
async def live_static(app_id: uuid.UUID, path: str, ctx: Auth, db: DbSession) -> Response:
    if not _NOVNC_PATH.match(path):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    try:
        await apps.own(db, ctx.user.id, app_id)
    except apps.ApplicationNotFoundError as exc:
        raise _errors(exc) from exc
    if not await _live_allowed(db, ctx.user.id, app_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The live view is open only while the agent works."
        )
    base = get_settings().browser_live_url.rstrip("/")
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(f"{base}/{path}")
    if r.status_code != 200:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return Response(
        r.content,
        media_type=r.headers.get("content-type", "application/octet-stream"),
        # Shown in an iframe on the application page (same origin through the web app's proxy)
        # and nowhere else.
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Security-Policy": "frame-ancestors 'self'",
        },
    )


@router.websocket("/applications/{app_id}/live/websockify")
async def live_socket(websocket: WebSocket, app_id: uuid.UUID) -> None:
    origin = websocket.headers.get("origin", "")
    if origin and origin not in get_settings().cors_origins and not _same_host(websocket):
        await websocket.close(code=4403)
        return
    token = websocket.cookies.get(SESSION_COOKIE)
    async with get_session_factory()() as db:
        resolved = await auth_service.resolve_session(db, token) if token else None
        if resolved is None or not await _live_allowed(db, resolved[0].id, app_id):
            await websocket.close(code=4401)
            return
    # noVNC asks for "binary" in some versions and for no subprotocol in others: echo what
    # was asked (a browser rejects a subprotocol it didn't request).
    asked = websocket.scope.get("subprotocols") or []
    proto = "binary" if "binary" in asked else None
    await websocket.accept(subprotocol=proto)
    upstream_url = (
        get_settings().browser_live_url.replace("http", "ws", 1).rstrip("/") + "/websockify"
    )
    try:
        subprotocols = [Subprotocol(proto)] if proto else None
        async with websockets.connect(upstream_url, subprotocols=subprotocols, max_size=None) as up:

            async def to_browser() -> None:
                while True:
                    msg = await websocket.receive()
                    if msg.get("type") == "websocket.disconnect":
                        return
                    if msg.get("bytes") is not None:
                        await up.send(msg["bytes"])
                    elif msg.get("text") is not None:
                        await up.send(msg["text"])

            async def to_user() -> None:
                async for data in up:
                    if isinstance(data, bytes):
                        await websocket.send_bytes(data)
                    else:
                        await websocket.send_text(data)

            tasks = [asyncio.create_task(to_browser()), asyncio.create_task(to_user())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
    except (OSError, websockets.WebSocketException):
        pass
    with contextlib.suppress(Exception):
        await websocket.close()


def _same_host(websocket: WebSocket) -> bool:
    """The live page is served by this API, so its own origin is allowed too."""
    origin = websocket.headers.get("origin", "")
    host = websocket.headers.get("host", "")
    return bool(host) and origin.split("://", 1)[-1] == host
