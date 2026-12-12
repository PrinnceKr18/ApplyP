"""The application tracker (M8): statuses after submitting, notes, reminders, timeline,
analytics and the CSV export. Every query is scoped to the signed-in user."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse

from app.api.deps import Auth, DbSession
from app.api.v1.applications import _HANDLED, _detail, _errors
from app.schemas.applications import ApplicationDetail
from app.schemas.tracking import (
    AnalyticsOut,
    FunnelStep,
    MarkAppliedIn,
    NoteIn,
    NoteOut,
    ReminderDoneIn,
    ReminderIn,
    ReminderOut,
    SourceStats,
    StatusIn,
    TimelineItemOut,
    TrackerRow,
    WeekCount,
)
from app.services import applications as apps
from app.services import audit, tracking

router = APIRouter(tags=["tracking"])

_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


def _reminder(r: tracking.ReminderView) -> ReminderOut:
    return ReminderOut(
        id=r.id, application_id=r.application_id, title=r.title, due_at=r.due_at,
        done_at=r.done_at, due=r.due, job_title=r.job_title, company=r.company,
    )  # fmt: skip


@router.get("/tracker", response_model=list[TrackerRow])
async def tracker(
    ctx: Auth,
    db: DbSession,
    state: Annotated[list[str] | None, Query(max_length=20)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sent: bool = False,
) -> list[TrackerRow]:
    """Your applications with source, status and next reminder. ``sent`` keeps only those sent."""
    found = await tracking.rows(db, ctx.user, states=state, q=q, sent_only=sent)
    return [TrackerRow.model_validate(r, from_attributes=True) for r in found]


@router.get("/tracker/analytics", response_model=AnalyticsOut)
async def analytics(ctx: Auth, db: DbSession) -> AnalyticsOut:
    a = await tracking.analytics(db, ctx.user)
    return AnalyticsOut(
        total=a.total, by_state=a.by_state,
        funnel=[FunnelStep(label=k, count=v) for k, v in a.funnel],
        submitted=a.submitted, responded=a.responded, interviews=a.interviews, offers=a.offers,
        response_rate=a.response_rate, interview_rate=a.interview_rate,
        median_days_to_response=a.median_days_to_response,
        weekly=[WeekCount(week_start=w, submitted=n) for w, n in a.weekly],
        by_source=[SourceStats(**s) for s in a.by_source],
        reminders_due=a.reminders_due,
    )  # fmt: skip


@router.get("/tracker/export.csv")
async def export_csv(
    ctx: Auth,
    db: DbSession,
    state: Annotated[list[str] | None, Query(max_length=20)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sent: bool = False,
) -> StreamingResponse:
    """The tracker as CSV (the same filters). Notes' text stays out; the data export has it."""
    found = await tracking.rows(db, ctx.user, states=state, q=q, sent_only=sent)
    urls = await tracking.apply_urls(db, [r.id for r in found])
    await audit.record(db, action="tracker.exported", user_id=ctx.user.id,
                       details={"rows": len(found)})  # fmt: skip
    await db.commit()
    name = f"applyp-applications-{datetime.now(UTC):%Y-%m-%d}.csv"
    return StreamingResponse(
        tracking.csv_lines(found, urls),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"',
                 "Cache-Control": "no-store"},
    )  # fmt: skip


@router.post("/applications/{app_id}/status", response_model=ApplicationDetail)
async def set_status(
    app_id: uuid.UUID, body: StatusIn, ctx: Auth, db: DbSession
) -> ApplicationDetail:
    """Record what the employer did (under review, interview, offer, rejected)."""
    try:
        await tracking.set_status(db, ctx.user, app_id, body.state, body.note)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, app_id)


@router.post("/applications/mark-applied", response_model=ApplicationDetail, status_code=201)
async def mark_applied(body: MarkAppliedIn, ctx: Auth, db: DbSession) -> ApplicationDetail:
    """Track an application you made yourself, outside ApplyP. Nothing is sent anywhere."""
    try:
        a = await tracking.mark_applied(db, ctx.user, body.job_id, body.applied_at)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return await _detail(db, ctx, a.id)


@router.get("/applications/{app_id}/timeline", response_model=list[TimelineItemOut])
async def timeline(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> list[TimelineItemOut]:
    try:
        items = await tracking.timeline(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return [TimelineItemOut.model_validate(i, from_attributes=True) for i in items]


@router.get("/applications/{app_id}/notes", response_model=list[NoteOut])
async def list_notes(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> list[NoteOut]:
    try:
        found = await tracking.notes(db, ctx.user, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return [NoteOut(id=n.id, body=n.body, created_at=n.created_at) for n in found]


@router.post("/applications/{app_id}/notes", response_model=NoteOut, status_code=201)
async def add_note(app_id: uuid.UUID, body: NoteIn, ctx: Auth, db: DbSession) -> NoteOut:
    try:
        n = await tracking.add_note(db, ctx.user, app_id, body.body)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return NoteOut(id=n.id, body=n.body, created_at=n.created_at)


@router.delete("/notes/{note_id}", status_code=204)
async def delete_note(note_id: uuid.UUID, ctx: Auth, db: DbSession) -> Response:
    try:
        await tracking.delete_note(db, ctx.user, note_id)
    except tracking.NotFoundError as exc:
        raise _NOT_FOUND from exc
    return Response(status_code=204)


@router.get("/reminders", response_model=list[ReminderOut])
async def list_reminders(
    ctx: Auth,
    db: DbSession,
    open_only: Annotated[bool, Query(alias="open")] = True,
    within_days: Annotated[int | None, Query(ge=0, le=366)] = None,
) -> list[ReminderOut]:
    """Your reminders, soonest first (``open`` only by default)."""
    found = await tracking.reminders(db, ctx.user, open_only=open_only, within_days=within_days)
    return [_reminder(r) for r in found]


@router.get("/applications/{app_id}/reminders", response_model=list[ReminderOut])
async def app_reminders(app_id: uuid.UUID, ctx: Auth, db: DbSession) -> list[ReminderOut]:
    try:
        await apps.own(db, ctx.user.id, app_id)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return [_reminder(r) for r in await tracking.reminders(db, ctx.user, app_id=app_id)]


@router.post("/applications/{app_id}/reminders", response_model=ReminderOut, status_code=201)
async def add_reminder(
    app_id: uuid.UUID, body: ReminderIn, ctx: Auth, db: DbSession
) -> ReminderOut:
    try:
        r = await tracking.add_reminder(db, ctx.user, app_id, body.title, body.due_at)
    except _HANDLED as exc:
        raise _errors(exc) from exc
    return _reminder(r)


@router.patch("/reminders/{reminder_id}", status_code=204)
async def set_reminder_done(
    reminder_id: uuid.UUID, body: ReminderDoneIn, ctx: Auth, db: DbSession
) -> Response:
    try:
        await tracking.set_reminder_done(db, ctx.user, reminder_id, body.done)
    except tracking.NotFoundError as exc:
        raise _NOT_FOUND from exc
    return Response(status_code=204)


@router.delete("/reminders/{reminder_id}", status_code=204)
async def delete_reminder(reminder_id: uuid.UUID, ctx: Auth, db: DbSession) -> Response:
    try:
        await tracking.delete_reminder(db, ctx.user, reminder_id)
    except tracking.NotFoundError as exc:
        raise _NOT_FOUND from exc
    return Response(status_code=204)
