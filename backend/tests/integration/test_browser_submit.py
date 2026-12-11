"""Approval compliance, browser half (M7): real submissions on the mock sites, with a real
Chromium (run in the browser image, like test_browser_agent.py). The mock server records every
submission it receives (field names only), so "submitted exactly once, and only after approval"
is checked where it matters: at the receiving end."""

# ruff: noqa: F811  (the browser fixtures are shared from test_browser_agent)

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.browser.service import Agent
from app.core.redis import get_redis
from app.db.models.applications import AgentRun, Application, Approval, FormSnapshot
from app.db.models.audit import AuditLog
from app.db.models.user import User
from app.services import applications as apps
from app.services import submission as guard
from app.services.keyring import user_cipher
from tests.integration.test_browser_agent import (  # noqa: F401  (fixtures)
    MOCK,
    _answer,
    _no_submissions_yet,
    _started,
    _state,
    api,
    pw,
    sites,
)

pytestmark = pytest.mark.integration


async def _filled(pw: Any, api: httpx.AsyncClient, db: AsyncSession) -> tuple[Agent, uuid.UUID]:
    """The multi-step mock form, filled by the agent (answering what it asks) and waiting for
    review."""
    app_id, run_id = await _started(api, db, "kestrel-sde")
    agent = Agent(pw)
    await agent.start(run_id)
    for _ in range(5):
        app, _run, iv = await _state(db, app_id)
        if app.state != "waiting_human":
            break
        assert iv is not None
        user = await db.get(User, app.user_id)
        assert user is not None
        answers = [
            {"field_ref": f["ref"], "question": f["label"], "field_key": f["key"],
             "answer": _answer(f)}
            for f in iv.fields
        ]  # fmt: skip
        await apps.save_answers(db, user, app_id, answers)
        await agent.resume(run_id)
    app, run, _iv = await _state(db, app_id)
    assert app.state == "ready_for_review", (app.state, run.error_detail)
    assert MOCK.SUBMISSIONS == []  # filling never submits
    return agent, app_id


async def _why(db: AsyncSession, submit_run: uuid.UUID) -> tuple[Any, ...]:
    """Why a submit run did not end in "submitted" (for the assertion message)."""
    db.expire_all()
    run = await db.get(AgentRun, submit_run)
    approval = (
        await db.execute(select(Approval).where(Approval.submit_run_id == submit_run))
    ).scalar_one_or_none()
    return (
        run and (run.status, run.error_code, run.error_detail),
        approval and (approval.outcome, approval.detail),
    )


async def _approve(db: AsyncSession, app_id: uuid.UUID) -> tuple[uuid.UUID, str]:
    await get_redis().delete(apps.COMMANDS)
    db.expire_all()
    app = await db.get(Application, app_id)
    assert app is not None and app.payload_hash
    user = await db.get(User, app.user_id)
    assert user is not None
    await guard.approve(db, user, app_id, app.payload_hash)
    cmd = json.loads((await get_redis().lrange(apps.COMMANDS, -1, -1))[0])  # type: ignore[misc]
    assert cmd["cmd"] == "submit"
    return uuid.UUID(cmd["run_id"]), cmd["token"]


async def test_an_approved_form_is_submitted_exactly_once(
    pw: Any, api: httpx.AsyncClient, db: AsyncSession
) -> None:
    agent, app_id = await _filled(pw, api, db)
    submit_run, token = await _approve(db, app_id)
    assert MOCK.SUBMISSIONS == []  # approving alone sends nothing

    await agent.start(submit_run, token=token)

    app, run, _ = await _state(db, app_id)
    assert app.state == "submitted", await _why(db, submit_run)
    assert run.kind == "submit" and run.status == "succeeded"
    assert app.submit_confirmed is True and "received" in (app.confirmation_text or "")
    assert len(MOCK.SUBMISSIONS) == 1
    sent = MOCK.SUBMISSIONS[0]
    assert sent["form"].endswith("/careers/kestrel-sde-multistep.html")
    assert {"fullName", "emailAddr", "expectedCtc", "resumeFile", "declaration"} <= set(
        sent["fields"]
    )
    approval = await guard.latest_approval(db, app_id)
    assert approval is not None and approval.outcome == "submitted" and approval.redeemed_at
    pages = (
        (await db.execute(select(FormSnapshot).where(FormSnapshot.run_id == submit_run)))
        .scalars()
        .all()
    )
    assert pages[-1].adapter == "confirmation" and pages[-1].screenshot_key
    logged = (await db.execute(select(AuditLog.action))).scalars().all()
    assert {"application.approved", "application.submit_permit", "application.submitted"} <= set(
        logged
    )
    assert submit_run not in agent.sessions

    # Submitted is final: no second approval, no deleting.
    user = await db.get(User, app.user_id)
    assert user is not None
    with pytest.raises(apps.ApplicationError):
        await guard.approve(db, user, app_id, app.payload_hash or "")
    assert not apps.deletable(app)
    assert len(MOCK.SUBMISSIONS) == 1


async def test_a_changed_value_is_never_submitted(
    pw: Any, api: httpx.AsyncClient, db: AsyncSession
) -> None:
    agent, app_id = await _filled(pw, api, db)
    submit_run, token = await _approve(db, app_id)
    # Something alters an approved value after approval (here: the stored expected CTC).
    approval = await guard.latest_approval(db, app_id)
    assert approval is not None
    app = await db.get(Application, app_id)
    assert app is not None
    user = await db.get(User, app.user_id)
    assert user is not None
    cipher = await user_cipher(db, user)
    tampered = 0
    for row in (
        await db.execute(select(FormSnapshot).where(FormSnapshot.run_id == approval.fill_run_id))
    ).scalars():
        fields = json.loads(cipher.decrypt(row.fields_encrypted, apps.snapshot_aad(row.id)))
        for f in fields:
            if f["label"].startswith("Expected CTC"):
                f["value"] = "60"
                tampered += 1
        row.fields_encrypted = cipher.encrypt(json.dumps(fields), apps.snapshot_aad(row.id))
    assert tampered == 1
    await db.commit()

    await agent.start(submit_run, token=token)

    app, run, _ = await _state(db, app_id)
    assert MOCK.SUBMISSIONS == []
    assert app.state == "ready_for_review" and run.kind == "fill"  # back to the approved fill
    db.expire_all()
    approval = await guard.latest_approval(db, app_id)
    assert approval is not None and approval.outcome == "mismatch"
    submit = await db.get(AgentRun, submit_run)
    assert submit is not None and submit.status == "failed" and submit.error_code == "mismatch"


async def test_an_expired_approval_is_refused_then_can_be_given_again(
    pw: Any, api: httpx.AsyncClient, db: AsyncSession
) -> None:
    agent, app_id = await _filled(pw, api, db)
    submit_run, token = await _approve(db, app_id)
    past = datetime.now(UTC) - timedelta(seconds=1)
    await db.execute(
        update(Approval).where(Approval.submit_run_id == submit_run).values(expires_at=past)
    )
    await db.commit()

    await agent.start(submit_run, token=token)

    app, _run, _ = await _state(db, app_id)
    assert app.state == "ready_for_review" and MOCK.SUBMISSIONS == []
    db.expire_all()
    approval = await guard.latest_approval(db, app_id)
    assert approval is not None and approval.outcome == "expired"

    # The same reviewed form can be approved again, and then it is submitted, once.
    submit_run, token = await _approve(db, app_id)
    await agent.start(submit_run, token=token)
    app, run, _ = await _state(db, app_id)
    assert app.state == "submitted", await _why(db, submit_run)
    assert len(MOCK.SUBMISSIONS) == 1
