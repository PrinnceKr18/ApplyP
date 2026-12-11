"""SubmissionGuard: nothing is submitted without the user's approval of that exact form.

1. The fill run ends with every page's fields and values stored (encrypted) and a payload hash.
2. **approve**: the user approves what they reviewed, by its hash. That writes an approval and
   issues a single-use token (valid ``submit_token_ttl_s``; only its SHA-256 is stored), which
   goes to the browser agent with a "submit" command.
3. The agent opens the form again, fills exactly the approved values, and hashes the result.
4. **redeem**: the token is marked used (once, atomically, whatever happens next), then it must
   be the right token, unexpired, for an application still approved, and the new hash must
   equal the approved one. Only then is a ``SubmitPermit`` issued; ``actions.press_submit``
   needs it to press the final submit button.
5. Any mismatch (the site changed its form, the approval expired, a value differs) sends the
   application back to review: the user approves again.

Every step is written to the audit log. Submitting is possible only on allowed (mock) hosts.
"""

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.browser.permit import SubmitPermit, _issue
from app.core.config import get_settings
from app.db.models.applications import AgentRun, Application, Approval
from app.db.models.user import User
from app.db.session import get_session_factory
from app.services import applications as apps
from app.services import audit


class GuardError(Exception):
    """The submission is refused. ``reason``: invalid | expired | mismatch | state."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def utcnow() -> datetime:
    return datetime.now(UTC)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def required_gaps(steps: list[dict]) -> list[str]:  # type: ignore[type-arg]
    """Required fields the form would be sent without."""
    return [
        f["label"] or f["ref"]
        for s in steps
        for f in s["fields"]
        if f["required"] and f["status"] != "filled"
    ]


async def latest_approval(db: AsyncSession, app_id: uuid.UUID) -> Approval | None:
    rows = await db.execute(
        select(Approval)
        .where(Approval.application_id == app_id)
        .order_by(desc(Approval.created_at))
    )
    return rows.scalars().first()


async def approve(
    db: AsyncSession, user: User, app_id: uuid.UUID, payload_hash: str
) -> Application:
    """The user approves the filled form they reviewed (identified by its hash): queue the
    submission. Raises ApplicationNotFoundError or ApplicationError."""
    app = await apps.own(db, user.id, app_id)
    run = await apps.current_run(db, app)
    if app.state != "ready_for_review" or run is None or run.kind != "fill" or not app.payload_hash:
        raise apps.ApplicationError(
            "Only a filled form that is ready for your review can be approved."
        )
    if not hmac.compare_digest(payload_hash, app.payload_hash):
        raise apps.ApplicationError(
            "The form changed since you opened it. Review it again before approving."
        )
    if not apps.fillable(app.apply_url):
        raise apps.ApplicationError("ApplyP submits only on the mock practice sites.")
    gaps = required_gaps(await apps.snapshots(db, user, app))
    if gaps:
        raise apps.ApplicationError(
            "These required fields are empty, so the site would reject the form: "
            + "; ".join(gaps[:5])
            + ". Fill again after answering them."
        )

    token = secrets.token_urlsafe(32)
    submit_run = AgentRun(
        application_id=app.id,
        kind="submit",
        status="queued",
        langgraph_thread_id=str(uuid.uuid4()),
        attempt=run.attempt,
    )
    db.add(submit_run)
    await db.flush()
    approval = Approval(
        application_id=app.id,
        user_id=user.id,
        fill_run_id=run.id,
        submit_run_id=submit_run.id,
        payload_hash=app.payload_hash,
        token_hash=_token_hash(token),
        expires_at=utcnow() + timedelta(seconds=get_settings().submit_token_ttl_s),
        outcome="pending",
    )
    db.add(approval)
    await db.flush()
    app.current_run_id = submit_run.id
    await apps.transition(db, app, "approved", "user", "You approved this form")
    await audit.record(
        db,
        action="application.approved",
        user_id=user.id,
        entity_type="application",
        entity_id=str(app.id),
        details={"approval_id": str(approval.id), "payload_hash": app.payload_hash},
    )
    await db.commit()
    await apps._send("submit", submit_run.id, token=token)
    return app


async def redeem(approval_id: uuid.UUID, token: str, payload_hash: str) -> SubmitPermit:
    """Use the approval's token, once. Returns the permit to press submit, or raises GuardError
    (and records why)."""
    async with get_session_factory()() as db:
        now = utcnow()
        row = (
            await db.execute(
                update(Approval)
                .where(Approval.id == approval_id, Approval.redeemed_at.is_(None))
                .values(redeemed_at=now)
                .returning(
                    Approval.token_hash,
                    Approval.expires_at,
                    Approval.payload_hash,
                    Approval.application_id,
                    Approval.user_id,
                )
            )
        ).first()
        if row is None:
            await db.rollback()
            raise GuardError("invalid", "This approval was already used.")
        token_hash, expires_at, approved_hash, app_id, user_id = row
        app = await db.get(Application, app_id)
        reason, message = "", ""
        if not hmac.compare_digest(token_hash, _token_hash(token)):
            reason, message = "invalid", "The approval token is not valid."
        elif expires_at < now:
            reason, message = "expired", "The approval expired before the browser got to it."
        elif app is None or app.state != "submitting":
            reason, message = "state", "The application is no longer waiting to be submitted."
        elif not hmac.compare_digest(approved_hash, payload_hash):
            reason, message = (
                "mismatch",
                "The form filled again doesn't match what you approved (the site may have "
                "changed it). Nothing was submitted.",
            )
        elif not apps.fillable(app.apply_url):
            reason, message = "invalid", "ApplyP submits only on the mock practice sites."
        await audit.record(
            db,
            action="application.submit_permit" if not reason else "application.submit_refused",
            actor="agent",
            user_id=user_id,
            entity_type="application",
            entity_id=str(app_id),
            details={"approval_id": str(approval_id), "reason": reason or "ok"},
        )
        if reason:
            await db.execute(
                update(Approval)
                .where(Approval.id == approval_id)
                .values(outcome=reason if reason != "state" else "invalid", detail=message)
            )
            await db.commit()
            raise GuardError(reason, message)
        await db.commit()
        return _issue(approval_id, payload_hash)


async def finish(approval_id: uuid.UUID, outcome: str, detail: str = "") -> None:
    async with get_session_factory()() as db:
        await db.execute(
            update(Approval)
            .where(Approval.id == approval_id, Approval.outcome == "pending")
            .values(outcome=outcome, detail=detail[:2000])
        )
        await db.commit()


async def reject(db: AsyncSession, user: User, app_id: uuid.UUID) -> Application:
    """The user decides not to apply. The application stays, closed."""
    app = await apps.own(db, user.id, app_id)
    if app.state != "ready_for_review":
        raise apps.ApplicationError("Only a form waiting for your review can be rejected.")
    await apps.transition(db, app, "rejected_by_user", "user", "You decided not to submit")
    await audit.record(
        db,
        action="application.rejected_by_user",
        user_id=user.id,
        entity_type="application",
        entity_id=str(app.id),
        details={},
    )
    await db.commit()
    return app
