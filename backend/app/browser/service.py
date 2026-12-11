"""The browser agent service (runs in the browser container: ``python -m app.browser.service``).

It takes commands from Redis (start, resume, cancel), opens one Chromium per run on the
container's virtual display, and drives the fill as a LangGraph graph::

    fill ──waiting_human──▶ pause (interrupt) ──resume──▶ fill
      └──ready_for_review / failed──▶ end            └──cancel──▶ end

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

from app.browser import actions, engine
from app.browser.engine import FillResult, StepReport
from app.browser.resolve import Context, Drafted, Resolution
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.redis import get_redis
from app.db.models.applications import (
    AgentEvent,
    AgentRun,
    Application,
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
from app.services import generated as docs
from app.services import matching as matching_service
from app.services import profile as profile_service
from app.services import questions as question_service
from app.services import storage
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


class RunState(TypedDict, total=False):
    run_id: str
    outcome: str
    command: str


# ---------- database helpers (short sessions) ----------


async def _db() -> AsyncSession:
    return get_session_factory()()


async def emit(s: Session, level: str, message: str, payload: dict[str, Any]) -> None:
    if s.cancelled:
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
        if app_state == "ready_for_review" and s.result:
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


# ---------- the graph ----------


class Agent:
    def __init__(self, pw: Any) -> None:
        self.pw = pw
        self.sessions: dict[uuid.UUID, Session] = {}
        self.active: uuid.UUID | None = None
        self.queue: list[uuid.UUID] = []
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
                gateway=s.gateway,
                emit=sink,
                prior_steps=s.steps,
                prior_resolutions=s.resolutions,
                start_index=start,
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
        elif result.outcome == "ready_for_review":
            await _set_status(s, "succeeded", "ready_for_review", "Stopped before submitting")
        else:
            await emit(s, "error", result.detail or "The agent stopped.", {"reason": result.reason})
            await _set_status(
                s, "failed", "failed", result.detail, (result.reason or "failed", result.detail)
            )
        return {"outcome": result.outcome}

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

    async def start(self, run_id: uuid.UUID) -> None:
        async with await _db() as db:
            run = await db.get(AgentRun, run_id)
            if run is None or run.status != "queued":
                return
            app = await db.get(Application, run.application_id)
            if app is None:
                return
            user_id = app.user_id
        if self.active is not None and self.active != run_id:
            if run_id not in self.queue:
                self.queue.append(run_id)
            return
        self.active = run_id
        s = Session(run_id, app.id, user_id, Path(tempfile.mkdtemp(prefix="applyp-run-")))
        self.sessions[run_id] = s
        try:
            await _set_status(s, "running", None)
            await emit(s, "info", "Preparing your documents and answers.", {})
            app = await _prepare(s)
            await emit(s, "info", "Opening the application form.", {"url": app.apply_url})
            await _open_browser(s, self.pw, app.apply_url)
            await self.graph.ainvoke({"run_id": str(run_id)}, self._config(s))  # type: ignore[arg-type]
        except Cancelled:
            await self._finish_cancelled(s)
        except Exception as exc:
            log.exception("browser.start_failed", run_id=str(run_id))
            with contextlib.suppress(Cancelled):
                await emit(s, "error", f"Couldn't start: {exc}"[:500], {})
            await _set_status(s, "failed", "failed", str(exc), ("start_failed", str(exc)))
        await self._after(s)

    async def resume(self, run_id: uuid.UUID) -> None:
        s = self.sessions.get(run_id)
        if s is None or s.result is None or s.result.outcome != "waiting_human":
            return
        s.idle_deadline = None
        await _resolve_interventions(s, "resumed")
        await _set_status(s, "running", "filling", "You resumed the agent")
        await emit(s, "info", "Resumed. Checking the page again.", {})
        try:
            await self.graph.ainvoke(Command(resume="resume"), self._config(s))  # type: ignore[arg-type]
        except Cancelled:
            await self._finish_cancelled(s)
        await self._after(s)

    async def cancel(self, run_id: uuid.UUID) -> None:
        if run_id in self.queue:
            self.queue.remove(run_id)
            s = Session(run_id, uuid.uuid4(), uuid.uuid4(), Path(tempfile.gettempdir()))
            async with await _db() as db:
                run = await db.get(AgentRun, run_id)
                if run is not None:
                    s.application_id = run.application_id
                    app = await db.get(Application, run.application_id)
                    s.user_id = app.user_id if app else s.user_id
            await _set_status(s, "cancelled", "docs_review", "Cancelled before it started")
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

    async def _finish_cancelled(self, s: Session) -> None:
        await _resolve_interventions(s, "cancelled")
        s.cancelled = False
        with contextlib.suppress(Cancelled):
            await emit(s, "info", "Cancelled. The browser was closed.", {})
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
            handler = {"start": agent.start, "resume": agent.resume, "cancel": agent.cancel}.get(
                msg.get("cmd", "")
            )
            if handler is not None:
                asyncio.create_task(handler(run_id))


if __name__ == "__main__":
    asyncio.run(main())
