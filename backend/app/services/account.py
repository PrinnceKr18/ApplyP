"""Your data: export everything ApplyP holds about you, or delete your account (M8).

Both need your password again, since a signed-in browser left open is not enough to take or
destroy someone's data.

The audit log is append-only and hash-chained, so deleting an account keeps its entries; they
hold the account's id, actions and redacted details, never profile data, answers or documents.
"""

import io
import json
import shutil
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import verify_password
from app.db.models.applications import (
    AgentRun,
    ApplicationAnswer,
    ApplicationStatusHistory,
    Approval,
    FormSnapshot,
)
from app.db.models.audit import AuditLog
from app.db.models.document import Document, ResumeDraft
from app.db.models.generated import AnswerBankEntry, GeneratedDocument
from app.db.models.jobs import Job
from app.db.models.matching import MatchResult
from app.db.models.user import User
from app.services import applications as apps
from app.services import audit, storage, tracking
from app.services.auth import revoke_all_sessions
from app.services.keyring import user_cipher
from app.services.profile import get_profile
from app.services.questions import _aad as answer_bank_aad
from app.services.resume import _draft_aad

log = get_logger(__name__)


class WrongPasswordError(Exception):
    pass


def check_password(user: User, password: str) -> None:
    if not verify_password(user.password_hash, password):
        raise WrongPasswordError


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


async def export_zip(db: AsyncSession, user: User) -> bytes:
    """A ZIP of JSON files (and your uploaded files), decrypted. Screenshots are not included."""
    cipher = await user_cipher(db, user)
    files: dict[str, Any] = {}
    files["account.json"] = {
        "email": user.email,
        "created_at": _iso(user.created_at),
        "privacy_consent_at": _iso(user.privacy_consent_at),
        "privacy_notice_version": user.privacy_notice_version,
    }
    profile = await get_profile(db, user)
    files["profile.json"] = profile.model_dump(mode="json") if profile else None

    uploads: list[tuple[str, bytes]] = []
    docs = (await db.execute(select(Document).where(Document.user_id == user.id))).scalars().all()
    files["uploaded_documents.json"] = []
    for d in docs:
        name = f"uploads/{d.id}-{Path(d.filename).name}"
        try:
            uploads.append((name, storage.get(d.storage_key, d.id, cipher)))
        except (FileNotFoundError, ValueError):
            name = ""
        files["uploaded_documents.json"].append(
            {"id": str(d.id), "kind": d.kind, "filename": d.filename, "mime_type": d.mime_type,
             "sha256": d.sha256, "uploaded_at": _iso(d.created_at), "file": name or None}
        )  # fmt: skip
    drafts = (
        (await db.execute(select(ResumeDraft).where(ResumeDraft.user_id == user.id)))
        .scalars()
        .all()
    )
    files["resume_parsing_drafts.json"] = [
        {"id": str(r.id), "status": r.status, "created_at": _iso(r.created_at),
         "parsed": json.loads(cipher.decrypt(r.payload_encrypted, _draft_aad(r)))
         if r.payload_encrypted else None}
        for r in drafts
    ]  # fmt: skip
    generated = await db.execute(
        select(GeneratedDocument).where(GeneratedDocument.user_id == user.id)
    )
    files["tailored_documents.json"] = [
        {"id": str(g.id), "kind": g.kind, "status": g.status, "job_title": g.job_title,
         "company": g.company, "content": g.content, "fact_check": g.report,
         "created_at": _iso(g.created_at), "approved_at": _iso(g.approved_at)}
        for g in generated.scalars()
    ]  # fmt: skip
    bank = await db.execute(select(AnswerBankEntry).where(AnswerBankEntry.user_id == user.id))
    files["answer_bank.json"] = [
        {"question": a.question, "category": a.category, "sensitive": a.is_sensitive,
         "answer": cipher.decrypt(a.answer_encrypted, answer_bank_aad(a.id))}
        for a in bank.scalars()
    ]  # fmt: skip
    jobs = await db.execute(select(Job).where(Job.owner_user_id == user.id))
    files["jobs_you_added.json"] = [
        {"id": str(j.id), "title": j.title, "location": j.location_raw, "apply_url": j.apply_url,
         "description": j.description_text}
        for j in jobs.scalars()
    ]  # fmt: skip
    matches = await db.execute(select(MatchResult).where(MatchResult.user_id == user.id))
    files["match_scores.json"] = [
        {"job_id": str(m.job_id), "overall": m.overall, "recommendation": m.recommendation,
         "components": m.components, "matched_skills": m.matched_skills,
         "missing_required": m.missing_required, "explanation": m.explanation,
         "computed_at": _iso(m.computed_at)}
        for m in matches.scalars()
    ]  # fmt: skip
    files["applications.json"] = await _applications(db, user, cipher)
    entries = await db.execute(
        select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.seq)
    )
    files["audit_log.json"] = [
        {"seq": e.seq, "at": _iso(e.ts), "actor": e.actor, "action": e.action,
         "entity_type": e.entity_type, "entity_id": e.entity_id, "details": e.details}
        for e in entries.scalars()
    ]  # fmt: skip
    files["README.txt"] = (
        "Your ApplyP data, exported "
        f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC.\n"
        "Every file is JSON (UTF-8). uploads/ holds the files you uploaded.\n"
        "Screenshots of filled forms are not included.\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, value in files.items():
            data = value if isinstance(value, str) else json.dumps(value, indent=2, default=str)
            z.writestr(f"applyp-export/{name}", data)
        for name, blob in uploads:
            z.writestr(f"applyp-export/{name}", blob)
    await audit.record(db, action="account.exported", user_id=user.id)
    await db.commit()
    return buf.getvalue()


async def _applications(db: AsyncSession, user: User, cipher: Any) -> list[dict[str, Any]]:
    out = []
    for a in await apps.list_for(db, user.id):
        history = await db.execute(
            select(ApplicationStatusHistory)
            .where(ApplicationStatusHistory.application_id == a.id)
            .order_by(ApplicationStatusHistory.created_at)
        )
        answers = await db.execute(
            select(ApplicationAnswer).where(ApplicationAnswer.application_id == a.id)
        )
        runs = await db.execute(select(AgentRun.id).where(AgentRun.application_id == a.id))
        run_ids = [r for (r,) in runs.tuples().all()]
        pages = (
            await db.execute(select(FormSnapshot).where(FormSnapshot.run_id.in_(run_ids)))
            if run_ids
            else None
        )
        approvals = await db.execute(select(Approval).where(Approval.application_id == a.id))
        out.append(
            {
                "id": str(a.id), "job_title": a.job_title, "company": a.company,
                "apply_url": a.apply_url, "state": a.state, "submitted_at": _iso(a.submitted_at),
                "submitted_via": a.submitted_via, "confirmation_text": a.confirmation_text,
                "created_at": _iso(a.created_at),
                "status_history": [
                    {"from": h.from_state, "to": h.to_state, "by": h.actor, "note": h.note,
                     "at": _iso(h.created_at)}
                    for h in history.scalars()
                ],
                "your_answers": [
                    {"question": x.question, "field_key": x.field_key,
                     "answer": cipher.decrypt(x.answer_encrypted, apps.answer_aad(x.id))}
                    for x in answers.scalars()
                ],
                "filled_pages": [
                    {"run_id": str(p.run_id), "step": p.step_index, "url": p.page_url,
                     "fields": json.loads(cipher.decrypt(p.fields_encrypted,
                                                         apps.snapshot_aad(p.id)))}
                    for p in (pages.scalars() if pages is not None else [])
                ],
                "approvals": [
                    {"at": _iso(x.created_at), "payload_hash": x.payload_hash,
                     "outcome": x.outcome, "detail": x.detail}
                    for x in approvals.scalars()
                ],
                "notes": [
                    {"at": _iso(n.created_at), "text": n.body}
                    for n in await tracking.notes(db, user, a.id)
                ],
                "reminders": [
                    {"title": r.title, "due_at": _iso(r.due_at), "done_at": _iso(r.done_at)}
                    for r in await tracking.reminders(db, user, app_id=a.id)
                ],
            }
        )  # fmt: skip
    return out


async def delete_account(db: AsyncSession, user: User) -> None:
    """Delete the account and everything it owns: rows (by cascade) and stored files."""
    user_id = user.id
    for a in await apps.list_for(db, user_id):
        run = await apps.current_run(db, a)
        if run is not None and run.status in apps.ACTIVE_RUN:
            await apps._send("cancel", run.id)
    await revoke_all_sessions(db, user_id)
    await audit.record(db, action="account.deleted", user_id=user_id)
    await db.delete(user)
    await db.commit()
    _delete_files(user_id)
    log.info("account.deleted", user_id=str(user_id))


def _delete_files(user_id: uuid.UUID) -> None:
    root = Path(get_settings().storage_dir).resolve()
    folder = (root / str(user_id)).resolve()
    if root in folder.parents and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
