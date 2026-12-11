"""The fill loop: observe → map → resolve → act → verify, step by step, until the final submit
button (stop: ready for the user's review), a blocker, or a required answer only the user can
give (pause: waiting for the user)."""

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.browser import actions, blockers
from app.browser.adapters import Adapter, pick
from app.browser.formmodel import Page, observe
from app.browser.mapping import Mapping, map_field
from app.browser.resolve import Context, Resolution, resolve
from app.llm.gateway import LLMGateway

MAX_STEPS = 10

Outcome = Literal["ready_for_review", "waiting_human", "failed"]
EventSink = Callable[[str, str, dict[str, Any]], Awaitable[None]]  # level, message, payload


@dataclass
class FieldReport:
    ref: str
    label: str
    type: str
    required: bool
    section: str
    key: str
    mapped_by: str
    confidence: float
    status: str
    source: str
    display: str
    note: str
    fact_ids: list[str]
    verified: bool | None  # None when nothing was filled
    options: list[str] = field(default_factory=list)  # choices, for select / radio fields


@dataclass
class StepReport:
    index: int
    url: str
    title: str
    adapter: str
    fields: list[FieldReport]
    errors: list[str]


@dataclass
class FillResult:
    outcome: Outcome
    steps: list[StepReport] = field(default_factory=list)
    reason: str | None = None  # captcha | login | mfa | missing_answer | validation | no_form | ...
    detail: str = ""
    pending: list[FieldReport] = field(default_factory=list)  # what the user must answer
    payload_hash: str | None = None
    submit_button: str | None = None

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


async def _noop(level: str, message: str, payload: dict[str, Any]) -> None:
    return None


def _file_digest(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def payload_hash(steps: list[StepReport], resolutions: dict[str, Resolution]) -> str:
    """SHA-256 over every value the form would submit (files by content), in a stable order."""
    items = []
    for s in steps:
        for f in s.fields:
            r = resolutions.get(f"{s.index}:{f.ref}")
            if r is None or r.status != "filled" or r.value is None:
                continue
            value = _file_digest(r.value) if f.type == "file" else r.value.strip()
            items.append([s.index, f.ref, value])
    return hashlib.sha256(json.dumps(sorted(items)).encode()).hexdigest()


async def fill(
    page: Any,
    ctx: Context,
    *,
    gateway: LLMGateway | None = None,
    emit: EventSink = _noop,
    prior_steps: list[StepReport] | None = None,
    prior_resolutions: dict[str, Resolution] | None = None,
    start_index: int | None = None,
) -> FillResult:
    """Fill the application open in ``page`` (a Playwright ``Page``), starting where it is.

    When resuming, ``start_index`` is the index of the step now on screen: the last recorded
    step if the pause happened on it (missing answer, validation), else the next one."""
    steps = list(prior_steps or [])
    resolutions = dict(prior_resolutions or {})
    adapter: Adapter | None = None
    start = len(steps) if start_index is None else start_index
    steps = [s for s in steps if s.index < start]

    for index in range(start, start + MAX_STEPS):
        seen = await observe(page)
        blocker = blockers.detect(seen)
        if blocker:
            await emit("warning", blocker.detail, {"reason": blocker.reason, "url": seen.url})
            return FillResult("waiting_human", steps, blocker.reason, blocker.detail)
        if not seen.fields:
            return FillResult(
                "waiting_human", steps, "no_form", "No application form found on this page."
            )
        adapter = adapter or pick(seen)
        await emit(
            "info",
            f"Step {index + 1}: {len(seen.fields)} fields ({adapter.name} form).",
            {"url": seen.url},
        )

        report = await _fill_step(page, seen, adapter, ctx, gateway, index, resolutions)
        steps = [s for s in steps if s.index != index] + [report]
        filled = sum(1 for f in report.fields if f.status == "filled")
        await emit("info", f"Filled {filled} of {len(report.fields)} fields.", {"step": index})
        bad = [f for f in report.fields if f.verified is False]
        if bad:
            detail = "Some values didn't stick: " + ", ".join(f.label or f.ref for f in bad[:5])
            await emit("warning", detail, {"step": index})
            return FillResult("waiting_human", steps, "validation", detail, bad)

        pending = [f for f in report.fields if f.status == "needs_user" and f.required]
        if pending:
            detail = f"{len(pending)} required question(s) need your answer."
            await emit("warning", detail, {"fields": [f.label for f in pending]})
            return FillResult("waiting_human", steps, "missing_answer", detail, pending)

        nxt = adapter.next_button(seen)
        if nxt is not None:
            await actions.press_next(page, adapter, nxt)
            after = await observe(page)
            if after.errors and {f.ref for f in after.fields} == {f.ref for f in seen.fields}:
                detail = "The form didn't accept this step: " + "; ".join(after.errors[:3])
                await emit("warning", detail, {"step": index})
                return FillResult("waiting_human", steps, "validation", detail)
            continue

        submit = adapter.submit_button(seen)
        if submit is None:
            return FillResult(
                "waiting_human", steps, "no_submit", "No next or submit button found."
            )
        h = payload_hash(steps, resolutions)
        await emit(
            "success", f"Reached “{submit.text}”. Stopped before submitting.", {"payload_hash": h}
        )
        return FillResult("ready_for_review", steps, payload_hash=h, submit_button=submit.text)

    return FillResult("failed", steps, "too_many_steps", f"Stopped after {MAX_STEPS} steps.")


async def _fill_step(
    page: Any,
    seen: Page,
    adapter: Adapter,
    ctx: Context,
    gateway: LLMGateway | None,
    index: int,
    resolutions: dict[str, Resolution],
) -> StepReport:
    reports: list[FieldReport] = []
    for f in seen.fields:
        m: Mapping = await map_field(f, adapter.field_overrides, gateway)
        r = await resolve(f, m.key, ctx)
        await actions.apply(page, f, r)
        resolutions[f"{index}:{f.ref}"] = r
        verified: bool | None = None
        if r.status == "filled" and r.value is not None:
            got = await actions.read_back(page, f)
            verified = (got == "1") if f.type == "file" else got.strip() == r.value.strip()
        reports.append(
            FieldReport(
                ref=f.ref,
                label=f.label,
                type=f.type,
                required=f.required,
                section=f.section,
                key=m.key,
                mapped_by=m.source,
                confidence=m.confidence,
                status=r.status,
                source=r.source,
                display=r.display if r.status == "filled" else "",
                note=r.note,
                fact_ids=r.fact_ids,
                verified=verified,
                options=[o.label or o.value for o in f.options][:50],
            )
        )
    return StepReport(index, seen.url, seen.title, adapter.name, reports, seen.errors)
