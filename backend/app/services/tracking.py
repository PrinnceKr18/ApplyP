"""Tracking applications after they are sent (M8): statuses the user records, notes, follow-up
reminders, a timeline, the tracker list, analytics and a CSV export.

ApplyP doesn't read email: what the employer does (under review, interview, offer, rejected) is
recorded by the user, through the same transition validator as every other state change
(``applications.transition``). Notes and reminder titles are encrypted with the user's key."""

import csv
import io
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.applications import (
    AgentRun,
    Application,
    ApplicationNote,
    ApplicationStatusHistory,
    Approval,
    Reminder,
)
from app.db.models.jobs import Job, JobPosting, JobSource
from app.db.models.user import User
from app.services import applications as apps
from app.services import audit
from app.services import matching as matching_service
from app.services.keyring import user_cipher

# Statuses after the application was sent, in funnel order.
TRACKING = ("submitted", "under_review", "interview", "offer", "rejected")
RESPONDED = ("under_review", "interview", "offer", "rejected")
# Where "I applied myself" may be recorded from (nothing of the agent's is in flight).
MANUAL_FROM = ("docs_review", "failed", "rejected_by_user")
NOTE_MAX = 5000
TITLE_MAX = 200


class TrackingError(apps.ApplicationError):
    pass


class NotFoundError(Exception):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def note_aad(note_id: uuid.UUID) -> bytes:
    return b"application_note:" + note_id.bytes


def reminder_aad(reminder_id: uuid.UUID) -> bytes:
    return b"reminder:" + reminder_id.bytes


# ---------- statuses ----------


async def set_status(
    db: AsyncSession, user: User, app_id: uuid.UUID, to: str, note: str = ""
) -> Application:
    """Record what the employer did. Only after the application was sent."""
    app = await apps.own(db, user.id, app_id)
    if app.state not in TRACKING or to not in TRACKING:
        raise TrackingError("Statuses like interview or offer apply once the application is sent.")
    if to == app.state:
        raise TrackingError("That's already its status.")
    await apps.transition(db, app, to, "user", note.strip()[:500])
    await audit.record(
        db,
        action="application.status",
        user_id=user.id,
        entity_type="application",
        entity_id=str(app.id),
        details={"to": to},
    )
    await db.commit()
    await db.refresh(app)  # updated_at is set by the database
    return app


async def mark_applied(
    db: AsyncSession, user: User, job_id: uuid.UUID, applied_at: datetime | None = None
) -> Application:
    """Track an application the user made themselves, outside ApplyP (any job they can see).

    Nothing is sent anywhere: this only records it, so it shows up in the tracker."""
    job, company = await matching_service.visible_job(db, user.id, job_id)
    when = applied_at or now()
    if when > now() + timedelta(minutes=5) or when.year < 2000:
        raise TrackingError("The date you applied can't be in the future.")
    app = (
        await db.execute(
            select(Application).where(Application.user_id == user.id, Application.job_id == job.id)
        )
    ).scalar_one_or_none()
    if app is None:
        app = Application(
            user_id=user.id,
            job_id=job.id,
            state="docs_review",
            job_title=job.title[:300],
            company=company[:300],
            apply_url=job.apply_url or "",
        )
        db.add(app)
        await db.flush()
        await apps.transition(db, app, "docs_review", "user", "Added to the tracker")
    elif app.state not in MANUAL_FROM:
        raise TrackingError(
            "This application is already sent or the agent is working on it."
            if app.state not in TRACKING
            else "This application is already in your tracker."
        )
    else:
        run = await apps.current_run(db, app)
        if run is not None and run.status in apps.ACTIVE_RUN:
            raise TrackingError("Stop the agent first.")
    await apps.transition(db, app, "submitted", "user", "You applied outside ApplyP")
    app.submitted_at, app.submitted_via = when, "manual"
    await audit.record(
        db,
        action="application.marked_applied",
        user_id=user.id,
        entity_type="application",
        entity_id=str(app.id),
        details={"job_id": str(job.id)},
    )
    await db.commit()
    await db.refresh(app)  # updated_at is set by the database
    return app


# ---------- notes ----------


@dataclass
class Note:
    id: uuid.UUID
    body: str
    created_at: datetime


async def add_note(db: AsyncSession, user: User, app_id: uuid.UUID, body: str) -> Note:
    app = await apps.own(db, user.id, app_id)
    text = body.strip()
    if not text:
        raise TrackingError("The note is empty.")
    # Timestamps set here: the session doesn't reload server defaults after a commit.
    row = ApplicationNote(
        id=uuid.uuid4(), application_id=app.id, user_id=user.id, created_at=now(), updated_at=now()
    )
    row.body_encrypted = (await user_cipher(db, user)).encrypt(text[:NOTE_MAX], note_aad(row.id))
    db.add(row)
    await db.commit()
    return Note(row.id, text[:NOTE_MAX], row.created_at)


async def notes(db: AsyncSession, user: User, app_id: uuid.UUID) -> list[Note]:
    await apps.own(db, user.id, app_id)
    cipher = await user_cipher(db, user)
    rows = await db.execute(
        select(ApplicationNote)
        .where(ApplicationNote.application_id == app_id, ApplicationNote.user_id == user.id)
        .order_by(desc(ApplicationNote.created_at))
    )
    return [
        Note(r.id, cipher.decrypt(r.body_encrypted, note_aad(r.id)), r.created_at)
        for r in rows.scalars()
    ]


async def delete_note(db: AsyncSession, user: User, note_id: uuid.UUID) -> None:
    row = await db.get(ApplicationNote, note_id)
    if row is None or row.user_id != user.id:
        raise NotFoundError
    await db.delete(row)
    await db.commit()


# ---------- reminders ----------


@dataclass
class ReminderView:
    id: uuid.UUID
    application_id: uuid.UUID
    title: str
    due_at: datetime
    done_at: datetime | None
    job_title: str = ""
    company: str = ""

    @property
    def due(self) -> bool:
        return self.done_at is None and self.due_at <= now()


async def add_reminder(
    db: AsyncSession, user: User, app_id: uuid.UUID, title: str, due_at: datetime
) -> ReminderView:
    app = await apps.own(db, user.id, app_id)
    text = title.strip() or "Follow up"
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=UTC)
    if due_at < now() - timedelta(days=1) or due_at > now() + timedelta(days=366):
        raise TrackingError("Pick a date within the next year.")
    row = Reminder(id=uuid.uuid4(), application_id=app.id, user_id=user.id, due_at=due_at)
    row.title_encrypted = (await user_cipher(db, user)).encrypt(
        text[:TITLE_MAX], reminder_aad(row.id)
    )
    db.add(row)
    await db.commit()
    return ReminderView(row.id, app.id, text[:TITLE_MAX], due_at, None, app.job_title, app.company)


async def _own_reminder(db: AsyncSession, user: User, reminder_id: uuid.UUID) -> Reminder:
    row = await db.get(Reminder, reminder_id)
    if row is None or row.user_id != user.id:
        raise NotFoundError
    return row


async def set_reminder_done(
    db: AsyncSession, user: User, reminder_id: uuid.UUID, done: bool
) -> None:
    row = await _own_reminder(db, user, reminder_id)
    row.done_at = now() if done else None
    await db.commit()


async def delete_reminder(db: AsyncSession, user: User, reminder_id: uuid.UUID) -> None:
    await db.delete(await _own_reminder(db, user, reminder_id))
    await db.commit()


async def reminders(
    db: AsyncSession,
    user: User,
    *,
    app_id: uuid.UUID | None = None,
    open_only: bool = False,
    within_days: int | None = None,
) -> list[ReminderView]:
    """The user's reminders, soonest first: for one application, or all of them."""
    q = (
        select(Reminder, Application.job_title, Application.company)
        .join(Application, Reminder.application_id == Application.id)
        .where(Reminder.user_id == user.id)
    )
    if app_id is not None:
        q = q.where(Reminder.application_id == app_id)
    if open_only:
        q = q.where(Reminder.done_at.is_(None))
    if within_days is not None:
        q = q.where(Reminder.due_at <= now() + timedelta(days=within_days))
    cipher = await user_cipher(db, user)
    rows = await db.execute(q.order_by(Reminder.done_at.is_not(None), Reminder.due_at))
    return [
        ReminderView(
            r.id,
            r.application_id,
            cipher.decrypt(r.title_encrypted, reminder_aad(r.id)),
            r.due_at,
            r.done_at,
            title,
            company,
        )
        for r, title, company in rows.all()
    ]


# ---------- timeline ----------


@dataclass
class TimelineItem:
    at: datetime
    kind: str  # status | note | approval | reminder
    title: str
    detail: str = ""
    actor: str = "user"


STATUS_TEXT = {
    "docs_review": "Started",
    "filling": "Agent filling the form",
    "waiting_human": "Agent waiting for you",
    "ready_for_review": "Filled, ready for your review",
    "approved": "You approved submitting",
    "submitting": "Submitting",
    "submitted": "Submitted",
    "rejected_by_user": "You decided not to submit",
    "failed": "Agent stopped",
    "withdrawn": "Withdrawn",
    "under_review": "Under review",
    "interview": "Interview",
    "offer": "Offer",
    "rejected": "Rejected by the employer",
}

APPROVAL_TEXT = {
    "pending": "Approval given",
    "submitted": "Approval used to submit",
    "mismatch": "Approval refused: the form had changed",
    "expired": "Approval expired before submitting",
    "invalid": "Approval couldn't be verified",
    "cancelled": "Submission stopped",
    "failed": "Submission didn't complete",
}


async def timeline(db: AsyncSession, user: User, app_id: uuid.UUID) -> list[TimelineItem]:
    """Everything that happened to one application, newest first."""
    await apps.own(db, user.id, app_id)
    items: list[TimelineItem] = []
    history = await db.execute(
        select(ApplicationStatusHistory).where(ApplicationStatusHistory.application_id == app_id)
    )
    for h in history.scalars():
        if h.from_state == h.to_state and h.from_state is not None:
            continue
        items.append(
            TimelineItem(h.created_at, "status", STATUS_TEXT.get(h.to_state, h.to_state),
                         h.note, h.actor)
        )  # fmt: skip
    for a in (
        await db.execute(select(Approval).where(Approval.application_id == app_id))
    ).scalars():
        items.append(TimelineItem(a.created_at, "approval", "You approved this form", "", "user"))
        if a.outcome not in ("pending", "submitted"):
            items.append(
                TimelineItem(a.updated_at, "approval", APPROVAL_TEXT[a.outcome], a.detail, "agent")
            )
    for n in await notes(db, user, app_id):
        items.append(TimelineItem(n.created_at, "note", "Note", n.body))
    for r in await reminders(db, user, app_id=app_id):
        items.append(
            TimelineItem(r.due_at, "reminder", f"Reminder: {r.title}",
                         "Done" if r.done_at else ("Due" if r.due else "Upcoming"))
        )  # fmt: skip
    items.sort(key=lambda i: i.at, reverse=True)
    return items


# ---------- the tracker ----------


@dataclass
class Row:
    id: uuid.UUID
    job_id: uuid.UUID | None
    job_title: str
    company: str
    location: str
    source: str
    state: str
    submitted_at: datetime | None
    submitted_via: str | None
    updated_at: datetime
    next_reminder: datetime | None = None
    notes: int = 0


async def _sources(db: AsyncSession, jobs: list[Job]) -> dict[uuid.UUID, str]:
    """Where each job came from: a configured source, your own import, or a practice site."""
    out: dict[uuid.UUID, str] = {}
    public = [j.id for j in jobs if j.owner_user_id is None]
    if public:
        rows = await db.execute(
            select(JobPosting.job_id, JobSource.name)
            .join(JobSource, JobPosting.source_id == JobSource.id)
            .where(JobPosting.job_id.in_(public))
            .order_by(JobPosting.first_seen_at)
        )
        for job_id, name in rows.all():
            out.setdefault(job_id, name)
    for j in jobs:
        if j.owner_user_id is not None:
            out[j.id] = "Practice (mock site)" if apps.fillable(j.apply_url) else "Added by you"
    return out


async def rows(
    db: AsyncSession,
    user: User,
    *,
    states: list[str] | None = None,
    q: str | None = None,
    sent_only: bool = False,
) -> list[Row]:
    query = select(Application, Job).outerjoin(Job, Application.job_id == Job.id)
    query = query.where(Application.user_id == user.id)
    if states:
        query = query.where(Application.state.in_(states))
    elif sent_only:
        query = query.where(Application.state.in_(TRACKING))
    if q and q.strip():
        term = q.strip()[:100].replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        like = f"%{term}%"
        query = query.where(or_(Application.job_title.ilike(like), Application.company.ilike(like)))
    found = (await db.execute(query.order_by(desc(Application.updated_at)))).all()
    jobs = [j for _, j in found if j is not None]
    source = await _sources(db, jobs)
    ids = [a.id for a, _ in found]
    next_due: dict[uuid.UUID, datetime] = {}
    counts: dict[uuid.UUID, int] = {}
    if ids:
        r = await db.execute(
            select(Reminder.application_id, func.min(Reminder.due_at))
            .where(Reminder.application_id.in_(ids), Reminder.done_at.is_(None))
            .group_by(Reminder.application_id)
        )
        next_due = dict(r.tuples().all())
        n = await db.execute(
            select(ApplicationNote.application_id, func.count())
            .where(ApplicationNote.application_id.in_(ids))
            .group_by(ApplicationNote.application_id)
        )
        counts = dict(n.tuples().all())
    return [
        Row(
            a.id,
            a.job_id,
            a.job_title,
            a.company,
            (j.location_raw if j is not None else "") or "",
            source.get(j.id, "Discovered") if j is not None else "Job removed",
            a.state,
            a.submitted_at,
            a.submitted_via,
            a.updated_at,
            next_due.get(a.id),
            counts.get(a.id, 0),
        )  # fmt: skip
        for a, j in found
    ]


# ---------- analytics ----------


@dataclass
class Analytics:
    total: int = 0
    by_state: dict[str, int] = field(default_factory=dict)
    funnel: list[tuple[str, int]] = field(default_factory=list)
    submitted: int = 0
    responded: int = 0
    interviews: int = 0
    offers: int = 0
    response_rate: float | None = None
    interview_rate: float | None = None
    median_days_to_response: float | None = None
    weekly: list[tuple[str, int]] = field(default_factory=list)  # (week start, submitted)
    by_source: list[dict[str, Any]] = field(default_factory=list)
    reminders_due: int = 0


def _ratio(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


async def analytics(db: AsyncSession, user: User, weeks: int = 8) -> Analytics:
    """Counts the user can check by hand: every number comes from their own records."""
    all_rows = await rows(db, user)
    out = Analytics(total=len(all_rows))
    out.by_state = dict(Counter(r.state for r in all_rows))
    ids = [r.id for r in all_rows]
    reached: dict[uuid.UUID, set[str]] = defaultdict(set)
    first_response: dict[uuid.UUID, datetime] = {}
    if ids:
        hist = await db.execute(
            select(
                ApplicationStatusHistory.application_id,
                ApplicationStatusHistory.to_state,
                ApplicationStatusHistory.created_at,
            )
            .where(ApplicationStatusHistory.application_id.in_(ids))
            .order_by(ApplicationStatusHistory.created_at)
        )
        for app_id, to, at in hist.tuples().all():
            reached[app_id].add(to)
            if to in RESPONDED:
                first_response.setdefault(app_id, at)
        filled_runs = await db.execute(
            select(AgentRun.application_id)
            .where(AgentRun.application_id.in_(ids), AgentRun.kind == "fill",
                   AgentRun.status == "succeeded")
            .distinct()
        )  # fmt: skip
        for (app_id,) in filled_runs.tuples().all():
            reached[app_id].add("ready_for_review")

    sent = [r for r in all_rows if r.state in TRACKING]
    out.submitted = len(sent)
    out.responded = sum(1 for r in sent if reached[r.id] & set(RESPONDED))
    out.interviews = sum(1 for r in sent if reached[r.id] & {"interview", "offer"})
    out.offers = sum(1 for r in sent if "offer" in reached[r.id])
    out.response_rate = _ratio(out.responded, out.submitted)
    out.interview_rate = _ratio(out.interviews, out.submitted)
    out.funnel = [
        ("Started", out.total),
        ("Filled", sum(1 for r in all_rows if "ready_for_review" in reached[r.id]
                       or r.state in TRACKING)),
        ("Submitted", out.submitted),
        ("Heard back", out.responded),
        ("Interview", out.interviews),
        ("Offer", out.offers),
    ]  # fmt: skip
    days = [
        (first_response[r.id] - r.submitted_at).total_seconds() / 86400
        for r in sent
        if r.id in first_response and r.submitted_at and first_response[r.id] >= r.submitted_at
    ]
    out.median_days_to_response = round(median(days), 1) if days else None

    today = now().date()
    start = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)
    per_week: Counter[str] = Counter()
    for r in sent:
        if r.submitted_at is not None:
            d = r.submitted_at.astimezone(UTC).date()
            if d >= start:
                per_week[(d - timedelta(days=d.weekday())).isoformat()] += 1
    out.weekly = [
        (
            (start + timedelta(weeks=i)).isoformat(),
            per_week[(start + timedelta(weeks=i)).isoformat()],
        )
        for i in range(weeks)
    ]
    by: dict[str, dict[str, Any]] = {}
    for r in sent:
        s = by.setdefault(r.source, {"source": r.source, "submitted": 0, "responded": 0,
                                     "interviews": 0})  # fmt: skip
        s["submitted"] += 1
        s["responded"] += bool(reached[r.id] & set(RESPONDED))
        s["interviews"] += bool(reached[r.id] & {"interview", "offer"})
    out.by_source = sorted(by.values(), key=lambda s: -s["submitted"])
    due = await db.execute(
        select(func.count())
        .select_from(Reminder)
        .where(Reminder.user_id == user.id, Reminder.done_at.is_(None), Reminder.due_at <= now())
    )
    out.reminders_due = int(due.scalar_one())
    return out


# ---------- CSV ----------

CSV_COLUMNS = [
    "Company", "Job title", "Location", "Source", "Status", "Applied on", "Sent by",
    "Last update", "Next reminder", "Notes", "Apply link",
]  # fmt: skip


SENT_BY = {"agent": "ApplyP (approved by you)", "manual": "You"}


def safe_cell(value: Any) -> str:
    """A spreadsheet must not run what a job title or company name says (CSV injection)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _date(d: datetime | None) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%d") if d else ""


def csv_lines(found: list[Row], urls: dict[uuid.UUID, str]) -> Iterator[str]:
    buf = io.StringIO()
    w = csv.writer(buf)

    def flush() -> str:
        out = buf.getvalue()
        buf.seek(0)
        buf.truncate()
        return out

    yield "﻿"  # so Excel reads UTF-8 (₹, names in Indian scripts)
    w.writerow(CSV_COLUMNS)
    yield flush()
    for r in found:
        w.writerow(
            [safe_cell(v) for v in (
                r.company, r.job_title, r.location, r.source, STATUS_TEXT.get(r.state, r.state),
                _date(r.submitted_at),
                SENT_BY.get(r.submitted_via or "", ""),
                _date(r.updated_at), _date(r.next_reminder), r.notes, urls.get(r.id, ""),
            )]
        )  # fmt: skip
        yield flush()


async def apply_urls(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    found = await db.execute(select(Application.id, Application.apply_url).where(
        Application.id.in_(ids)))  # fmt: skip
    return dict(found.tuples().all())
