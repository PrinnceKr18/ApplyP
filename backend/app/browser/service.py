"""The browser agent service (runs in the browser container: ``python -m app.browser.service``).

It takes commands from Redis (start, resume, cancel), opens one Chromium per run on the
container's virtual display, and drives the fill as a LangGraph graph::

    fill ──waiting_human──▶ pause (interrupt) ──resume──▶ fill
      └──ready_for_review / failed──▶ end            └──cancel──▶ end

A "submit" run (after the user approved the filled form) replays exactly the approved values,
asks SubmissionGuard to redeem the approval for the resulting hash, and only with the permit it
returns presses the final submit button (``app.services.submission``).

While a run waits for the user, its browser stays open (so the user can solve a CAPTCHA or
sign in through the live view, and the agent continues on the same page) for at most
``browser_idle_timeout_s``. One run is active at a time per container (one display); others
wait in the queue. If the service restarts, runs it was holding are marked failed, never
silently resumed.
"""

import asyncio
import contextlib
import json
import shutil
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.browser import actions, adapters, engine
from app.browser.engine import FillResult, StepReport
from app.browser.fields import category_of
from app.browser.formmodel import observe
from app.browser.resolve import Context, Drafted, Resolution
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.redis import get_redis
from app.db.models.applications import (
    AgentEvent,
    AgentRun,
    Application,
    Approval,
    FormSnapshot,
    HumanIntervention,
)
from app.db.models.user import User
from app.db.session import get_session_factory
from app.documents import questions as qa
from app.documents.factcheck import Context as FactContext
from app.documents.tailor import build_inputs
from app.llm.gateway import LLMGateway, build_gateway
from app.matching.taxonomy import get_taxonomy
from app.services import applications as apps
from app.services import audit, storage
from app.services import generated as docs
from app.services import matching as matching_service
from app.services import profile as profile_service
from app.services import questions as question_service
from app.services import submission as guard
from app.services.generated import load_facts
from app.services.keyring import user_cipher

log = get_logger(__name__)


class Cancelled(Exception):
    pass


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Session:
    run_id: uuid.UUID
    application_id: uuid.UUID
    user_id: uuid.UUID
    workdir: Path
    browser: Any = None
    context: Any = None
    page: Any = None
    ctx: Context | None = None
    gateway: LLMGateway | None = None
    steps: list[StepReport] = field(default_factory=list)
    resolutions: dict[str, Resolution] = field(default_factory=dict)
    result: FillResult | None = None
    cancelled: bool = False
    idle_deadline: datetime | None = None
    blocked: list[str] = field(default_factory=list)
    kind: str = "fill"  # fill | submit
    token: str | None = None  # submit runs: the approval's single-use token, until redeemed
    approval_id: uuid.UUID | None = None
    pinned: dict[str, Resolution] | None = None  # submit runs: the approved values
    # Set once the approval is redeemed: from then on a cancel can't interrupt the submission.
    committed: bool = False


class RunState(TypedDict, total=False):
    run_id: str
    outcome: str
    command: str


# ---------- database helpers (short sessions) ----------


async def _db() -> AsyncSession:
    return get_session_factory()()


async def emit(s: Session, level: str, message: str, payload: dict[str, Any]) -> None:
    if s.cancelled and not s.committed:
        raise Cancelled
    async with await _db() as db:
        seq = (
            await db.execute(
                select(func.coalesce(func.max(AgentEvent.seq), 0)).where(
                    AgentEvent.application_id == s.application_id
                )
            )
        ).scalar_one()
        db.add(
            AgentEvent(
                run_id=s.run_id,
                application_id=s.application_id,
                seq=seq + 1,
                level=level,
                message=message[:2000],
                payload=payload,
                created_at=utcnow(),
            )
        )
        await db.commit()


async def _set_status(
    s: Session,
    run_status: str,
    app_state: str | None,
    note: str = "",
    error: tuple[str, str] | None = None,
) -> None:
    async with await _db() as db:
        run = await db.get(AgentRun, s.run_id)
        app = await db.get(Application, s.application_id)
        if run is None or app is None:
            return
        run.status = run_status
        if run_status == "running" and run.started_at is None:
            run.started_at = utcnow()
        if run_status in ("succeeded", "failed", "cancelled"):
            run.ended_at = utcnow()
        if error:
            run.error_code, run.error_detail = error[0], error[1][:2000]
        if app_state and app.current_run_id == s.run_id and app.state != app_state:
            with contextlib.suppress(apps.ApplicationError):
                await apps.transition(db, app, app_state, "agent", note)
        if app_state == "ready_for_review" and s.result and s.kind == "fill":
            app.payload_hash = s.result.payload_hash
        await db.commit()


async def _resolve_interventions(s: Session, resolution: str) -> None:
    async with await _db() as db:
        await db.execute(
            update(HumanIntervention)
            .where(HumanIntervention.run_id == s.run_id, HumanIntervention.resolved_at.is_(None))
            .values(resolved_at=utcnow(), resolution=resolution)
        )
        await db.commit()


async def _save_snapshots(s: Session) -> None:
    """Every step's fields (encrypted) and a screenshot of the current page (encrypted)."""
    shot: bytes | None = None
    with contextlib.suppress(Exception):
        shot = await s.page.screenshot(full_page=True, type="png")
    async with await _db() as db:
        user = await db.get(User, s.user_id)
        if user is None:
            return
        cipher = await user_cipher(db, user)
        last = max((st.index for st in s.steps), default=-1)
        for st in s.steps:
            row = (
                await db.execute(
                    select(FormSnapshot).where(
                        FormSnapshot.run_id == s.run_id, FormSnapshot.step_index == st.index
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                row = FormSnapshot(
                    application_id=s.application_id,
                    run_id=s.run_id,
                    step_index=st.index,
                    page_url=st.url[:2000],
                    adapter=st.adapter,
                    fields_encrypted="",
                )
                db.add(row)
                await db.flush()
            fields = [f.__dict__ for f in st.fields]
            row.fields_encrypted = cipher.encrypt(json.dumps(fields), apps.snapshot_aad(row.id))
            row.page_url = st.url[:2000]
            if st.index == last and shot is not None:
                key = f"{s.user_id}/snapshots/{row.id}.bin"
                storage.put(key, row.id, shot, cipher)
                row.screenshot_key = key
        await db.commit()


# ---------- preparing a run ----------


async def _drafter(
    db_user: User, app: Application, gateway: LLMGateway | None
) -> Callable[[str], Any] | None:
    if gateway is None:
        return None
    async with await _db() as db:
        profile, _ = await matching_service.load_profile(db, db_user.id)
        facts = await load_facts(db, db_user.id)
        job_text = ""
        if app.job_id:
            with contextlib.suppress(Exception):
                job, _company = await matching_service.visible_job(db, db_user.id, app.job_id)
                job_text = job.description_text
    inputs = build_inputs(profile, facts)
    fctx = FactContext(
        facts=inputs.facts,
        taxonomy=get_taxonomy(),
        job_text=job_text,
        allowed_names=f"{app.job_title}\n{app.company}",
    )

    async def draft(question: str) -> Drafted | None:
        if qa.classify(question) in qa.SENSITIVE:
            return None  # never drafted, whatever the field was mapped to
        d = await qa.draft(gateway, question, inputs, fctx, app.job_title, app.company)
        if d.status != "drafted" or not d.sentences:
            return None
        ids = [i for _, fact_ids, _ in d.sentences for i in fact_ids]
        note = "Drafted from your profile and fact-checked."
        if d.problems:
            note += f" {len(d.problems)} sentence(s) failed the check and were removed."
        return Drafted(" ".join(t for t, _, _ in d.sentences), list(dict.fromkeys(ids)), note)

    return draft


async def _prepare(s: Session) -> Application:
    async with await _db() as db:
        app = await db.get(Application, s.application_id)
        user = await db.get(User, s.user_id)
        assert app is not None and user is not None
        # With the personal details (name, email, phone), which matching never decrypts.
        out = await profile_service.get_profile(db, user)
        if out is None:
            raise matching_service.NoProfileError
        profile = out.profile
        documents: dict[str, str] = {}
        letter_text = ""
        for kind, doc_id in (
            ("resume", app.resume_document_id),
            ("cover_letter", app.cover_letter_document_id),
        ):
            if doc_id is None:
                continue
            data, name = await docs.render_file(db, user, doc_id, "pdf")
            path = s.workdir / name
            path.write_bytes(data)
            documents[kind] = str(path)
            if kind == "cover_letter":
                d = await docs.detail(db, user.id, doc_id)
                content = d.content or {}
                letter_text = "\n\n".join(
                    [content.get("greeting", "")]
                    + [" ".join(x["text"] for x in p) for p in content.get("paragraphs", [])]
                    + [content.get("closing", ""), profile.personal.full_name]
                ).strip()
        bank = [
            qa.BankEntry(str(a.id), a.question, a.category, a.answer)
            for a in await question_service.list_answers(db, user)
        ]
        answers = await apps.user_answers(db, user, app.id)
    s.gateway = build_gateway()
    if not s.gateway.providers:
        s.gateway = None
    s.ctx = Context(
        profile=profile,
        documents=documents,
        cover_letter_text=letter_text,
        bank=bank,
        user_answers=answers,
        drafter=await _drafter(user, app, s.gateway),
    )
    return app


async def _open_browser(s: Session, pw: Any, url: str) -> None:
    settings = get_settings()
    s.browser = await pw.chromium.launch(
        headless=settings.browser_headless,
        args=["--no-first-run", "--disable-dev-shm-usage", "--window-position=0,0",
              "--window-size=1280,900"],
    )  # fmt: skip
    s.context = await s.browser.new_context(viewport={"width": 1280, "height": 820})
    await actions.fence(s.context, settings.browser_allowed_hosts, s.blocked)
    s.page = await s.context.new_page()
    await actions.goto(s.page, url, settings.browser_allowed_hosts)


async def _close(s: Session) -> None:
    for closer in (s.context, s.browser):
        if closer is not None:
            with contextlib.suppress(Exception):
                await closer.close()
    s.browser = s.context = s.page = None
    shutil.rmtree(s.workdir, ignore_errors=True)


# ---------- submitting ----------


async def _pinned(s: Session, fill_run_id: uuid.UUID) -> dict[str, Resolution]:
    """The values the user approved, page by page, from the approved fill run."""
    out: dict[str, Resolution] = {}
    async with await _db() as db:
        user = await db.get(User, s.user_id)
        assert user is not None
        cipher = await user_cipher(db, user)
        rows = (
            await db.execute(select(FormSnapshot).where(FormSnapshot.run_id == fill_run_id))
        ).scalars()
        for row in rows:
            for f in json.loads(cipher.decrypt(row.fields_encrypted, apps.snapshot_aad(row.id))):
                out[f"{row.step_index}:{f['ref']}"] = Resolution(
                    ref=f["ref"],
                    key=f["key"],
                    category=category_of(f["key"]),
                    status=f["status"],
                    value=f.get("value"),
                    display=f.get("display", ""),
                    source=f.get("source", "none"),
                    note=f.get("note", ""),
                    fact_ids=f.get("fact_ids", []),
                )
    return out


async def _save_confirmation(s: Session, url: str, index: int) -> None:
    """A screenshot of what the site showed after submitting (encrypted)."""
    shot: bytes | None = None
    with contextlib.suppress(Exception):
        shot = await s.page.screenshot(full_page=True, type="png")
    async with await _db() as db:
        user = await db.get(User, s.user_id)
        if user is None:
            return
        cipher = await user_cipher(db, user)
        row = FormSnapshot(
            application_id=s.application_id,
            run_id=s.run_id,
            step_index=index,
            page_url=url[:2000],
            adapter="confirmation",
            fields_encrypted="",
        )
        db.add(row)
        await db.flush()
        row.fields_encrypted = cipher.encrypt("[]", apps.snapshot_aad(row.id))
        if shot is not None:
            key = f"{s.user_id}/snapshots/{row.id}.bin"
            storage.put(key, row.id, shot, cipher)
            row.screenshot_key = key
        await db.commit()


async def _mark_submitted(s: Session, confirmed: bool | None, text: str) -> None:
    async with await _db() as db:
        run = await db.get(AgentRun, s.run_id)
        app = await db.get(Application, s.application_id)
        if run is None or app is None:
            return
        run.status, run.ended_at = "succeeded", utcnow()
        app.submitted_at = utcnow()
        app.submitted_via = "agent"
        app.submit_confirmed = confirmed
        app.confirmation_text = text[:2000] or None
        await apps.transition(db, app, "submitted", "agent", "Submitted with your approval")
        await audit.record(
            db,
            action="application.submitted",
            actor="agent",
            user_id=s.user_id,
            entity_type="application",
            entity_id=str(app.id),
            details={"approval_id": str(s.approval_id), "confirmed": confirmed},
        )
        await db.commit()
    if s.approval_id:
        await guard.finish(s.approval_id, "submitted", text)


async def _back_to_review(
    s: Session, outcome: str, code: str, detail: str, run_status: str = "failed"
) -> None:
    """The submission didn't happen: the approved fill is shown for review again, so the user
    can approve it again (or fill again if the site changed)."""
    if s.approval_id:
        await guard.finish(s.approval_id, outcome, detail)
    await _set_status(s, run_status, "ready_for_review", detail, (code, detail))
    async with await _db() as db:
        app = await db.get(Application, s.application_id)
        fill_run = (
            await db.execute(select(Approval.fill_run_id).where(Approval.submit_run_id == s.run_id))
        ).scalar_one_or_none()
        if app is not None and fill_run is not None and app.current_run_id == s.run_id:
            app.current_run_id = fill_run
            await db.commit()


# ---------- the graph ----------


class Agent:
    def __init__(self, pw: Any) -> None:
        self.pw = pw
        self.sessions: dict[uuid.UUID, Session] = {}
        self.active: uuid.UUID | None = None
        self.queue: list[uuid.UUID] = []
        self.tokens: dict[uuid.UUID, str] = {}  # submit runs waiting in the queue
        builder: StateGraph[RunState] = StateGraph(RunState)
        builder.add_node("fill", self._fill_node)
        builder.add_node("pause", self._pause_node)
        builder.add_edge(START, "fill")
        builder.add_conditional_edges(
            "fill", lambda st: "pause" if st["outcome"] == "waiting_human" else END
        )
        builder.add_conditional_edges(
            "pause", lambda st: "fill" if st.get("command") == "resume" else END
        )
        self.graph = builder.compile(checkpointer=MemorySaver())

    def _config(self, s: Session) -> dict[str, Any]:
        return {"configurable": {"thread_id": str(s.run_id)}}

    async def _fill_node(self, state: RunState) -> RunState:
        s = self.sessions[uuid.UUID(state["run_id"])]
        assert s.ctx is not None
        async with await _db() as db:
            user = await db.get(User, s.user_id)
            assert user is not None
            s.ctx.user_answers = await apps.user_answers(db, user, s.application_id)

        async def sink(level: str, message: str, payload: dict[str, Any]) -> None:
            await emit(s, level, message, payload)

        # After a pause on a step (missing answer, failed validation) the page is still on it.
        start: int | None = None
        prev = s.result
        if prev is not None and prev.reason in ("missing_answer", "validation", "no_submit"):
            start = max((st.index for st in prev.steps), default=0)
        try:
            result = await engine.fill(
                s.page,
                s.ctx,
                gateway=s.gateway if s.kind == "fill" else None,
                emit=sink,
                prior_steps=s.steps,
                prior_resolutions=s.resolutions,
                start_index=start,
                pinned=s.pinned,
            )
        except Cancelled:
            await self._finish_cancelled(s)
            return {"outcome": "cancelled"}
        except actions.ActionRefusedError as exc:
            result = FillResult("failed", s.steps, "refused", str(exc))
        except Exception as exc:  # recorded for the user; the browser is closed after
            log.exception("browser.fill_failed", run_id=str(s.run_id))
            result = FillResult("failed", s.steps, "error", f"The agent hit an error: {exc}"[:500])
        s.result = result
        s.steps = result.steps
        await _save_snapshots(s)
        if s.blocked:
            hosts = sorted({u.split("/")[2] for u in s.blocked if "//" in u})[:10]
            msg = f"Blocked {len(s.blocked)} request(s) to other sites."
            await emit(s, "warning", msg, {"hosts": hosts})
            s.blocked.clear()
        if result.outcome == "waiting_human":
            await self._open_intervention(s, result)
        elif result.outcome == "ready_for_review" and s.kind == "submit":
            return {"outcome": await self._submit(s, result)}
        elif result.outcome == "ready_for_review":
            await _set_status(s, "succeeded", "ready_for_review", "Stopped before submitting")
        else:
            await emit(s, "error", result.detail or "The agent stopped.", {"reason": result.reason})
            if s.kind == "submit":
                await _back_to_review(s, "failed", result.reason or "failed", result.detail)
            else:
                await _set_status(
                    s, "failed", "failed", result.detail, (result.reason or "failed", result.detail)
                )
        return {"outcome": result.outcome}

    async def _submit(self, s: Session, result: FillResult) -> str:
        """The approved form is filled again: redeem the approval for its hash, then submit."""
        assert s.approval_id is not None
        token, s.token = s.token or "", None
        h = result.payload_hash or ""
        try:
            permit = await guard.redeem(s.approval_id, token, h)
            s.committed = True
        except guard.GuardError as exc:
            await emit(s, "warning", f"{exc} Back to your review.", {"reason": exc.reason})
            await _back_to_review(s, exc.reason, exc.reason, str(exc))
            return "refused"
        before = await observe(s.page)
        adapter = adapters.pick(before)
        button = adapter.submit_button(before)
        if button is None:
            detail = "The submit button disappeared. Nothing was submitted."
            await emit(s, "warning", detail, {})
            await _back_to_review(s, "failed", "no_submit", detail)
            return "refused"
        await emit(s, "info", f"The form matches what you approved. Pressing “{button.text}”.", {})
        try:
            await actions.press_submit(s.page, adapter, button, permit, h)
        except actions.ActionRefusedError as exc:
            await emit(s, "warning", str(exc), {})
            await _back_to_review(s, "failed", "refused", str(exc))
            return "refused"
        with contextlib.suppress(Exception):
            await s.page.wait_for_load_state("load", timeout=10_000)
        after = await observe(s.page)
        confirmed, text = adapters.confirmation(before, after)
        await _save_confirmation(s, after.url, max((st.index for st in s.steps), default=-1) + 1)
        if confirmed is False:
            detail = f"The site didn't accept the form ({text}). It was not submitted."
            await emit(s, "warning", detail, {})
            await _back_to_review(s, "failed", "site_refused", detail)
            return "refused"
        if confirmed:
            await emit(s, "success", f"Submitted. The site said: “{text[:160]}”", {})
        else:
            await emit(
                s,
                "warning",
                "Submitted, but the site showed no confirmation. Check your email or the site "
                "before applying again.",
                {},
            )
        await _mark_submitted(s, confirmed, text)
        return "submitted"

    async def _open_intervention(self, s: Session, result: FillResult) -> None:
        fields = [
            {"ref": f.ref, "label": f.label, "key": f.key, "type": f.type, "required": f.required,
             "note": f.note, "options": f.options}
            for f in result.pending
        ]  # fmt: skip
        async with await _db() as db:
            db.add(
                HumanIntervention(
                    run_id=s.run_id,
                    application_id=s.application_id,
                    reason=result.reason or "unknown",
                    detail=result.detail,
                    fields=fields,
                )
            )
            await db.commit()
        s.idle_deadline = utcnow() + timedelta(seconds=get_settings().browser_idle_timeout_s)
        await _set_status(s, "waiting_human", "waiting_human", result.detail)

    async def _pause_node(self, state: RunState) -> RunState:
        command = interrupt({"run_id": state["run_id"]})
        return {"command": str(command)}

    # ----- commands -----

    async def start(self, run_id: uuid.UUID, token: str | None = None) -> None:
        async with await _db() as db:
            run = await db.get(AgentRun, run_id)
            if run is None or run.status != "queued":
                return
            app = await db.get(Application, run.application_id)
            if app is None:
                return
            user_id, kind = app.user_id, run.kind
            approval = (
                await db.execute(select(Approval).where(Approval.submit_run_id == run_id))
            ).scalar_one_or_none()
        if token is not None:
            self.tokens[run_id] = token
        if self.active is not None and self.active != run_id:
            if run_id not in self.queue:
                self.queue.append(run_id)
            return
        self.active = run_id
        s = Session(run_id, app.id, user_id, Path(tempfile.mkdtemp(prefix="applyp-run-")))
        s.kind, s.token = kind, self.tokens.pop(run_id, None)
        self.sessions[run_id] = s
        try:
            if kind == "submit":
                if approval is None or s.token is None:
                    s.approval_id = approval.id if approval else None
                    detail = "The approval was lost (the browser restarted). Approve again."
                    await _back_to_review(s, "expired", "expired", detail)
                    s.result = FillResult("failed", [], "expired")
                    await self._after(s)
                    return
                s.approval_id = approval.id
                await _set_status(s, "running", "submitting", "Submitting with your approval")
                await emit(s, "info", "Filling the form again with exactly what you approved.", {})
            else:
                await _set_status(s, "running", None)
                await emit(s, "info", "Preparing your documents and answers.", {})
            app = await _prepare(s)
            if approval is not None and kind == "submit":
                s.pinned = await _pinned(s, approval.fill_run_id)
                assert s.ctx is not None
                s.ctx.drafter = None
            await emit(s, "info", "Opening the application form.", {"url": app.apply_url})
            await _open_browser(s, self.pw, app.apply_url)
            await self.graph.ainvoke({"run_id": str(run_id)}, self._config(s))  # type: ignore[arg-type]
        except Cancelled:
            await self._finish_cancelled(s)
        except Exception as exc:
            log.exception("browser.start_failed", run_id=str(run_id))
            with contextlib.suppress(Cancelled):
                await emit(s, "error", f"Couldn't start: {exc}"[:500], {})
            if s.kind == "submit":
                await _back_to_review(s, "failed", "start_failed", f"Couldn't start: {exc}"[:500])
            else:
                await _set_status(s, "failed", "failed", str(exc), ("start_failed", str(exc)))
        await self._after(s)

    async def resume(self, run_id: uuid.UUID) -> None:
        s = self.sessions.get(run_id)
        if s is None or s.result is None or s.result.outcome != "waiting_human":
            return
        s.idle_deadline = None
        await _resolve_interventions(s, "resumed")
        state = "submitting" if s.kind == "submit" else "filling"
        await _set_status(s, "running", state, "You resumed the agent")
        await emit(s, "info", "Resumed. Checking the page again.", {})
        try:
            await self.graph.ainvoke(Command(resume="resume"), self._config(s))  # type: ignore[arg-type]
        except Cancelled:
            await self._finish_cancelled(s)
        await self._after(s)

    async def cancel(self, run_id: uuid.UUID) -> None:
        if run_id in self.queue:
            self.queue.remove(run_id)
            self.tokens.pop(run_id, None)
            s = Session(run_id, uuid.uuid4(), uuid.uuid4(), Path(tempfile.gettempdir()))
            async with await _db() as db:
                run = await db.get(AgentRun, run_id)
                if run is not None:
                    s.application_id, s.kind = run.application_id, run.kind
                    app = await db.get(Application, run.application_id)
                    s.user_id = app.user_id if app else s.user_id
                    approval = (
                        await db.execute(
                            select(Approval.id).where(Approval.submit_run_id == run_id)
                        )
                    ).scalar_one_or_none()
                    s.approval_id = approval
            await self._finish_cancelled(s, before_start=True)
            return
        live = self.sessions.get(run_id)
        if live is None:
            return
        s = live
        s.cancelled = True  # a running fill stops at its next step
        if s.result is not None and s.result.outcome == "waiting_human":
            await self.graph.ainvoke(Command(resume="cancel"), self._config(s))  # type: ignore[arg-type]
            await self._finish_cancelled(s)
            await self._after(s)

    async def _finish_cancelled(self, s: Session, before_start: bool = False) -> None:
        await _resolve_interventions(s, "cancelled")
        s.cancelled = False
        with contextlib.suppress(Cancelled):
            msg = (
                "Cancelled before it started."
                if before_start
                else "Cancelled. The browser was closed."
            )
            await emit(s, "info", msg, {})
        if s.kind == "submit":
            # Nothing was submitted: the filled form goes back to review.
            await _back_to_review(
                s, "cancelled", "cancelled", "You cancelled the submission.", "cancelled"
            )
        else:
            await _set_status(s, "cancelled", "docs_review", "Cancelled by you")
        s.result = FillResult("failed", s.steps, "cancelled")

    async def _after(self, s: Session) -> None:
        """Close a finished run's browser and start the next queued run."""
        if s.result is not None and s.result.outcome == "waiting_human" and not s.cancelled:
            return  # keep the browser open for the user
        await _close(s)
        self.sessions.pop(s.run_id, None)
        if self.active == s.run_id:
            self.active = None
        if self.queue:
            nxt = self.queue.pop(0)
            asyncio.create_task(self.start(nxt))

    async def expire_idle(self) -> None:
        now = utcnow()
        for s in list(self.sessions.values()):
            if s.idle_deadline and s.idle_deadline < now:
                s.idle_deadline = None
                await _resolve_interventions(s, "expired")
                with contextlib.suppress(Cancelled):
                    await emit(s, "warning", "Closed the browser after waiting 30 minutes.", {})
                if s.kind == "submit":
                    await _back_to_review(s, "expired", "expired", "Timed out waiting for you.")
                else:
                    await _set_status(s, "failed", "failed", "Timed out waiting for you",
                                      ("expired", "Timed out waiting for you."))  # fmt: skip
                s.result = FillResult("failed", s.steps, "expired")
                await self._after(s)


async def recover() -> list[uuid.UUID]:
    """At start-up: runs a previous process was holding can't continue (their browser is gone);
    queued runs are picked up again."""
    async with await _db() as db:
        stale = (
            await db.execute(
                select(AgentRun).where(AgentRun.status.in_(("running", "waiting_human")))
            )
        ).scalars()
        for run in stale:
            s = Session(run.id, run.application_id, uuid.uuid4(), Path(tempfile.gettempdir()))
            app = await db.get(Application, run.application_id)
            if app is not None:
                s.user_id = app.user_id
            await _resolve_interventions(s, "expired")
            if run.kind == "submit":
                s.kind = "submit"
                s.approval_id = (
                    await db.execute(select(Approval.id).where(Approval.submit_run_id == run.id))
                ).scalar_one_or_none()
                if run.status == "running":
                    # It may have been pressing submit: never retry on its own.
                    why = (
                        "The browser restarted while submitting. Check the site (or your email) "
                        "before trying again."
                    )
                    if s.approval_id:
                        await guard.finish(s.approval_id, "failed", why)
                    await _set_status(s, "failed", "failed", why, ("restarted", why))
                else:
                    why = "The browser restarted before submitting. Approve again."
                    await _back_to_review(s, "expired", "restarted", why)
                continue
            why = "The browser restarted. Start the agent again."
            await _set_status(s, "failed", "failed", "The browser restarted", ("restarted", why))
        queued = (
            await db.execute(select(AgentRun.id).where(AgentRun.status == "queued"))
        ).scalars()
        return list(queued)


async def main() -> None:
    from playwright.async_api import async_playwright

    redis = get_redis()
    async with async_playwright() as pw:
        agent = Agent(pw)
        for run_id in await recover():
            asyncio.create_task(agent.start(run_id))
        log.info("browser.service_ready")
        while True:
            item = await redis.blpop([apps.COMMANDS], timeout=30)  # type: ignore[misc]
            await agent.expire_idle()
            if item is None:
                continue
            try:
                msg = json.loads(item[1])
                run_id = uuid.UUID(msg["run_id"])
            except (ValueError, KeyError, TypeError):
                continue
            cmd = msg.get("cmd", "")
            if cmd == "submit":
                asyncio.create_task(agent.start(run_id, token=str(msg.get("token") or "")))
                continue
            handler = {"start": agent.start, "resume": agent.resume, "cancel": agent.cancel}.get(
                cmd
            )
            if handler is not None:
                asyncio.create_task(handler(run_id))


if __name__ == "__main__":
    asyncio.run(main())
