"""Applications: one per job, prepared by the browser agent up to the final submit button.

States::

    docs_review ──fill──▶ filling ──▶ ready_for_review ──approve──▶ approved ──▶ submitting
         ▲                  │  ▲          │      │  ▲                              │
         │                  ▼  │ resume   │      │  └── mismatch / expired ────────┤
         │             waiting_human      │      └──reject──▶ rejected_by_user       ▼
         └── cancel ────────┘             └──fill again──▶ filling             submitted
    filling / waiting_human / submitting ──▶ failed ──fill──▶ filling

After submitting, the user records what the employer does (app.services.tracking)::

    submitted ──▶ under_review ──▶ interview ──▶ offer
        │              │               │
        └──────────────┴───────────────┴──▶ rejected

An application the user made outside ApplyP can be tracked too: docs_review, failed or
rejected_by_user ──"I applied myself"──▶ submitted (``submitted_via = "manual"``).

Submitting is guarded by ``app.services.submission`` (approval token bound to the form's hash).

The browser agent runs in the browser container; it is sent commands over Redis.
"""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from sqlalchemy import desc, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.browser.actions import host_allowed
from app.core.config import get_settings
from app.core.redis import get_redis
from app.db.models.applications import (
    AgentEvent,
    AgentRun,
    Application,
    ApplicationAnswer,
    ApplicationStatusHistory,
    Approval,
    FormSnapshot,
    HumanIntervention,
)
from app.db.models.generated import GeneratedDocument
from app.db.models.jobs import Job
from app.db.models.user import User
from app.schemas.jobs import JobImportRequest
from app.services import audit
from app.services import matching as matching_service
from app.services.keyring import user_cipher

COMMANDS = "browser:commands"
CONFIG = Path(__file__).resolve().parents[3] / "config" / "mock_jobs.yaml"

TRANSITIONS: dict[str, set[str]] = {
    "docs_review": {"filling", "withdrawn", "submitted"},
    "filling": {"waiting_human", "ready_for_review", "failed", "docs_review", "withdrawn"},
    "waiting_human": {
        "filling", "submitting", "failed", "docs_review", "ready_for_review", "withdrawn"
    },
    "ready_for_review": {"filling", "approved", "rejected_by_user", "withdrawn"},
    "approved": {"submitting", "ready_for_review", "failed", "withdrawn"},
    "submitting": {"submitted", "waiting_human", "ready_for_review", "failed", "withdrawn"},
    # Tracking, recorded by the user (the employer's side; ApplyP doesn't read email).
    "submitted": {"under_review", "interview", "offer", "rejected"},
    "under_review": {"interview", "offer", "rejected"},
    "interview": {"offer", "rejected"},
    "offer": set(),
    "rejected": set(),
    "rejected_by_user": {"withdrawn", "submitted"},
    "failed": {"filling", "docs_review", "withdrawn", "submitted"},
    "withdrawn": set(),
}  # fmt: skip
ACTIVE_RUN = ("queued", "running", "waiting_human")


class ApplicationNotFoundError(Exception):
    pass


class ApplicationError(Exception):
    """Something the user can fix; the message says what."""


def utcnow() -> datetime:
    return datetime.now(UTC)


async def transition(
    db: AsyncSession, app: Application, to: str, actor: str, note: str = ""
) -> None:
    if to != app.state and to not in TRANSITIONS[app.state]:
        raise ApplicationError(f"Can't go from {app.state} to {to}.")
    # The agent reaches "submitted" only from "submitting" (after the SubmissionGuard); the
    # other ways in are the user recording an application they made themselves.
    if to == "submitted" and app.state != "submitting" and actor != "user":
        raise ApplicationError("Only the approved submit path can mark this submitted.")
    db.add(
        ApplicationStatusHistory(
            application_id=app.id,
            from_state=app.state,
            to_state=to,
            actor=actor,
            note=note,
            created_at=utcnow(),
        )
    )
    app.state = to


# ---------- creating ----------


def mock_jobs() -> list[dict[str, Any]]:
    # The repository's config/ (local runs), else the image's /app/config.
    candidates = (CONFIG, Path(__file__).resolve().parents[2] / "config" / "mock_jobs.yaml")
    path = next((p for p in candidates if p.exists()), Path("config/mock_jobs.yaml"))
    jobs: list[dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
    return jobs


def fillable(url: str | None) -> bool:
    return bool(url) and host_allowed(url or "", get_settings().browser_allowed_hosts)


async def _job_apply_url(db: AsyncSession, job: Job) -> str | None:
    return job.apply_url


async def create(db: AsyncSession, user: User, job_id: uuid.UUID) -> Application:
    """Raises JobNotFoundError, or ApplicationError when the job's site isn't allowed."""
    job, company = await matching_service.visible_job(db, user.id, job_id)
    existing = (
        await db.execute(
            select(Application).where(Application.user_id == user.id, Application.job_id == job.id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    url = await _job_apply_url(db, job)
    if not fillable(url):
        host = urlsplit(url).hostname if url else None
        raise ApplicationError(
            "In this version ApplyP fills only the mock application sites, never a real "
            f"employer's site{f' ({host})' if host else ''}. Try “Practice on a mock site”."
        )
    app = Application(
        user_id=user.id,
        job_id=job.id,
        state="docs_review",
        job_title=job.title[:300],
        company=company[:300],
        apply_url=url or "",
    )
    db.add(app)
    await db.flush()
    await transition(db, app, "docs_review", "user", "Application started")
    await audit.record(
        db,
        action="application.created",
        user_id=user.id,
        entity_type="application",
        entity_id=str(app.id),
        details={"job_id": str(job.id)},
    )
    await db.commit()
    return app


async def practice(db: AsyncSession, user: User, mock_id: str) -> Application:
    """Add a fictional mock-site job for this user (private) and start an application."""
    from app.services.jobs import import_job

    spec = next((j for j in mock_jobs() if j["id"] == mock_id), None)
    if spec is None:
        raise ApplicationNotFoundError
    url = f"{get_settings().mock_sites_url.rstrip('/')}/{spec['path']}"
    existing = (
        await db.execute(select(Job).where(Job.owner_user_id == user.id, Job.apply_url == url))
    ).scalar_one_or_none()
    if existing is not None:
        job_id = existing.id
    else:
        req = JobImportRequest(
            title=spec["title"],
            company=spec["company"],
            location=spec["location"],
            description=spec["description"],
            apply_url=url,
        )
        job_id, _ = await import_job(db, user.id, req, None)  # type: ignore[arg-type]
    return await create(db, user, job_id)


# ---------- reading ----------


async def own(db: AsyncSession, user_id: uuid.UUID, app_id: uuid.UUID) -> Application:
    app = await db.get(Application, app_id)
    if app is None or app.user_id != user_id:
        raise ApplicationNotFoundError
    return app


async def list_for(db: AsyncSession, user_id: uuid.UUID) -> list[Application]:
    rows = await db.execute(
        select(Application)
        .where(Application.user_id == user_id)
        .order_by(desc(Application.updated_at))
    )
    return list(rows.scalars())


async def current_run(db: AsyncSession, app: Application) -> AgentRun | None:
    return await db.get(AgentRun, app.current_run_id) if app.current_run_id else None


async def open_intervention(db: AsyncSession, run: AgentRun | None) -> HumanIntervention | None:
    if run is None:
        return None
    return (
        (
            await db.execute(
                select(HumanIntervention)
                .where(HumanIntervention.run_id == run.id, HumanIntervention.resolved_at.is_(None))
                .order_by(desc(HumanIntervention.created_at))
            )
        )
        .scalars()
        .first()
    )


async def shown_run_id(db: AsyncSession, app: Application) -> uuid.UUID | None:
    """The run whose pages to show: the current one, or, while a submission hasn't recorded
    its own pages yet, the fill run the user approved."""
    run = await current_run(db, app)
    if run is None:
        return None
    if run.kind == "submit":
        has_pages = (
            await db.execute(select(FormSnapshot.id).where(FormSnapshot.run_id == run.id).limit(1))
        ).first()
        if has_pages is None:
            approved = (
                await db.execute(
                    select(Approval.fill_run_id).where(Approval.submit_run_id == run.id)
                )
            ).scalar_one_or_none()
            return approved or run.id
    return run.id


async def snapshots(db: AsyncSession, user: User, app: Application) -> list[dict[str, Any]]:
    """The shown run's pages, decrypted."""
    run_id = await shown_run_id(db, app)
    if run_id is None:
        return []
    rows = (
        await db.execute(
            select(FormSnapshot)
            .where(FormSnapshot.run_id == run_id)
            .order_by(FormSnapshot.step_index)
        )
    ).scalars()
    cipher = await user_cipher(db, user)
    out = []
    for s in rows:
        fields = json.loads(cipher.decrypt(s.fields_encrypted, snapshot_aad(s.id)))
        out.append(
            {
                "step_index": s.step_index,
                "page_url": s.page_url,
                "adapter": s.adapter,
                "fields": fields,
                "has_screenshot": s.screenshot_key is not None,
            }
        )
    return out


def snapshot_aad(snapshot_id: uuid.UUID) -> bytes:
    return f"form_snapshots:{snapshot_id}:fields".encode()


async def events(
    db: AsyncSession, app: Application, after: int = 0, limit: int = 200
) -> list[AgentEvent]:
    rows = await db.execute(
        select(AgentEvent)
        .where(AgentEvent.application_id == app.id, AgentEvent.seq > after)
        .order_by(AgentEvent.seq)
        .limit(limit)
    )
    return list(rows.scalars())


async def approved_documents(
    db: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID | None
) -> dict[str, GeneratedDocument]:
    """The newest approved resume and cover letter for this job."""
    if job_id is None:
        return {}
    rows = (
        await db.execute(
            select(GeneratedDocument)
            .where(
                GeneratedDocument.user_id == user_id,
                GeneratedDocument.job_id == job_id,
                GeneratedDocument.status == "approved",
            )
            .order_by(desc(GeneratedDocument.approved_at))
        )
    ).scalars()
    out: dict[str, GeneratedDocument] = {}
    for d in rows:
        out.setdefault(d.kind, d)
    return out


# ---------- running ----------


async def _send(command: str, run_id: uuid.UUID, **extra: Any) -> None:
    message = json.dumps({"cmd": command, "run_id": str(run_id), **extra})
    await get_redis().rpush(COMMANDS, message)  # type: ignore[misc]


async def start_fill(db: AsyncSession, user: User, app_id: uuid.UUID) -> Application:
    app = await own(db, user.id, app_id)
    run = await current_run(db, app)
    if run is not None and run.status in ACTIVE_RUN:
        raise ApplicationError("The agent is already working on this application.")
    if app.state not in ("docs_review", "failed", "ready_for_review"):
        raise ApplicationError(f"Can't fill an application that is {app.state}.")
    docs = await approved_documents(db, user.id, app.job_id)
    if "resume" not in docs:
        raise ApplicationError(
            "Approve a tailored resume for this job first: the agent uploads only documents "
            "you approved."
        )
    app.resume_document_id = docs["resume"].id
    app.cover_letter_document_id = docs["cover_letter"].id if "cover_letter" in docs else None
    attempt = 1 + len(
        (await db.execute(select(AgentRun.id).where(AgentRun.application_id == app.id))).all()
    )
    run = AgentRun(
        application_id=app.id,
        kind="fill",
        status="queued",
        langgraph_thread_id=str(uuid.uuid4()),
        attempt=attempt,
    )
    db.add(run)
    await db.flush()
    app.current_run_id = run.id
    app.payload_hash = None
    await transition(db, app, "filling", "user", "Agent asked to fill the form")
    await audit.record(
        db,
        action="application.fill_requested",
        user_id=user.id,
        entity_type="application",
        entity_id=str(app.id),
        details={"run_id": str(run.id), "attempt": attempt},
    )
    await db.commit()
    await _send("start", run.id)
    return app


async def save_answers(
    db: AsyncSession, user: User, app_id: uuid.UUID, answers: list[dict[str, str]]
) -> None:
    """The user's answers for fields of this application (encrypted)."""
    app = await own(db, user.id, app_id)
    cipher = await user_cipher(db, user)
    for a in answers:
        new_id = uuid.uuid4()
        await db.execute(
            insert(ApplicationAnswer)
            .values(
                id=new_id,
                application_id=app.id,
                field_ref=a["field_ref"][:500],
                question=a["question"][:2000],
                field_key=a["field_key"][:64],
                answer_encrypted="",
            )
            .on_conflict_do_nothing(constraint="uq_application_answers_field")
        )
        row = (
            await db.execute(
                select(ApplicationAnswer).where(
                    ApplicationAnswer.application_id == app.id,
                    ApplicationAnswer.field_ref == a["field_ref"][:500],
                )
            )
        ).scalar_one()
        row.question = a["question"][:2000]
        row.answer_encrypted = cipher.encrypt(a["answer"], answer_aad(row.id))
    await db.commit()


def answer_aad(answer_id: uuid.UUID) -> bytes:
    return f"application_answers:{answer_id}:answer".encode()


async def user_answers(db: AsyncSession, user: User, app_id: uuid.UUID) -> dict[str, str]:
    rows = (
        await db.execute(
            select(ApplicationAnswer).where(ApplicationAnswer.application_id == app_id)
        )
    ).scalars()
    cipher = await user_cipher(db, user)
    return {r.field_ref: cipher.decrypt(r.answer_encrypted, answer_aad(r.id)) for r in rows}


async def resume(db: AsyncSession, user: User, app_id: uuid.UUID) -> Application:
    app = await own(db, user.id, app_id)
    run = await current_run(db, app)
    if app.state != "waiting_human" or run is None or run.status != "waiting_human":
        raise ApplicationError("The agent isn't waiting for you.")
    await _send("resume", run.id)
    return app


async def cancel(db: AsyncSession, user: User, app_id: uuid.UUID) -> Application:
    app = await own(db, user.id, app_id)
    run = await current_run(db, app)
    if run is None or run.status not in ACTIVE_RUN:
        raise ApplicationError("The agent isn't working on this application.")
    await _send("cancel", run.id)
    return app


# Submitted by ApplyP (or on the way): kept in the user's history.
KEEP = ("approved", "submitting", "submitted", "under_review", "interview", "offer", "rejected")


def deletable(app: Application) -> bool:
    # A record of an application made outside ApplyP is the user's own; they may remove it.
    return app.state not in KEEP or app.submitted_via == "manual"


async def withdraw(db: AsyncSession, user: User, app_id: uuid.UUID) -> None:
    app = await own(db, user.id, app_id)
    if not deletable(app):
        raise ApplicationError(
            "This application was approved for submission or submitted; it stays in your history."
        )
    run = await current_run(db, app)
    if run is not None and run.status in ACTIVE_RUN:
        await _send("cancel", run.id)
    await db.delete(app)
    await audit.record(
        db,
        action="application.deleted",
        user_id=user.id,
        entity_type="application",
        entity_id=str(app_id),
        details={},
    )
    await db.commit()
