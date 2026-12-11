"""Approval compliance (M7): nothing is submitted without the user's approval of that exact
form. SubmissionGuard against the real database; the browser half of the suite (a real submit
on the mock sites, and refusals) is in test_browser_submit.py.

Rules checked here:
- only a form that is ready for review, complete, on an allowed (mock) site, and identified by
  the hash the user reviewed can be approved; approving needs an explicit confirmation;
- an approval issues one token, stored only as a hash, valid for a few minutes;
- the token can be redeemed once, whatever the outcome; a wrong, expired or reused token, a
  changed form or an application no longer being submitted is refused, and recorded;
- the permit to press submit can't be forged, works once, and only for the approved hash;
- rejecting closes the application; approved and submitted ones can't be deleted;
- everything is private to its owner and written to the audit log.
"""

import hashlib
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx2 as httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_task_dispatcher
from app.api.v1.generated import get_doc_gateway
from app.browser import actions
from app.browser.adapters import GENERIC
from app.browser.formmodel import Button
from app.browser.permit import PermitError, SubmitPermit
from app.core.redis import get_redis
from app.db.models.applications import AgentRun, Application, Approval, FormSnapshot
from app.db.models.audit import AuditLog
from app.db.models.user import User
from app.main import create_app
from app.services import applications as apps
from app.services import submission as guard
from app.services.keyring import user_cipher
from tests.integration.test_applications import _approve_resume, _commands, _practice
from tests.integration.test_documents import _profile_doc, _save_profile, _sign_in

pytestmark = pytest.mark.integration

HASH = "a" * 64


@pytest.fixture
async def api() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_doc_gateway] = lambda: None
    app.dependency_overrides[get_task_dispatcher] = lambda: lambda t, u: None
    await get_redis().delete(apps.COMMANDS)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


def _field(ref: str, *, required: bool = True, filled: bool = True) -> dict[str, object]:
    return {
        "ref": ref, "label": ref.title(), "type": "text", "required": required, "section": "",
        "key": "full_name", "mapped_by": "label", "confidence": 0.95,
        "status": "filled" if filled else "needs_user", "source": "profile" if filled else "none",
        "display": "Asha Verma" if filled else "", "note": "", "fact_ids": [],
        "verified": True if filled else None, "options": [],
        "value": "Asha Verma" if filled else None,
    }  # fmt: skip


async def _ready(
    api: httpx.AsyncClient, db: AsyncSession, email: str = "a@example.com", *, complete: bool = True
) -> tuple[dict[str, str], uuid.UUID]:
    """A practice application the agent filled up to the submit button (as it would record it)."""
    h = await _sign_in(api, email)
    await _save_profile(api, h, _profile_doc())
    a = await _practice(api, h, "kestrel-sde")
    await _approve_resume(api, h, db, a["job_id"])
    r = await api.post(f"/api/v1/applications/{a['id']}/fill", headers=h)
    assert r.status_code == 202, r.text
    app_id = uuid.UUID(a["id"])
    app = await db.get(Application, app_id)
    assert app is not None
    run = await db.get(AgentRun, app.current_run_id)
    assert run is not None
    run.status = "succeeded"
    app.payload_hash = HASH
    await apps.transition(db, app, "ready_for_review", "agent")
    snap = FormSnapshot(
        application_id=app.id, run_id=run.id, step_index=0, page_url="http://mock-sites:8090/x",
        adapter="generic", fields_encrypted="",
    )  # fmt: skip
    db.add(snap)
    await db.flush()
    user = await db.get(User, app.user_id)
    assert user is not None
    fields = [_field("fullName"), _field("declaration", filled=complete)]
    snap.fields_encrypted = (await user_cipher(db, user)).encrypt(
        json.dumps(fields), apps.snapshot_aad(snap.id)
    )
    await db.commit()
    return h, app_id


async def _approve(api: httpx.AsyncClient, h: dict[str, str], app_id: uuid.UUID) -> str:
    r = await api.post(
        f"/api/v1/applications/{app_id}/approve",
        json={"payload_hash": HASH, "confirm": True},
        headers=h,
    )
    assert r.status_code == 202, r.text
    cmd = (await _commands())[-1]
    assert cmd["cmd"] == "submit"
    return cmd["token"]


async def _submitting(db: AsyncSession, app_id: uuid.UUID) -> Approval:
    """What the browser agent does when it picks the submission up."""
    db.expire_all()
    app = await db.get(Application, app_id)
    assert app is not None
    await apps.transition(db, app, "submitting", "agent")
    await db.commit()
    approval = await guard.latest_approval(db, app_id)
    assert approval is not None
    return approval


async def _back_to_review(db: AsyncSession, app_id: uuid.UUID) -> None:
    """What the browser agent does after a refused submission."""
    db.expire_all()
    app = await db.get(Application, app_id)
    approval = await guard.latest_approval(db, app_id)
    assert app is not None and approval is not None
    await apps.transition(db, app, "ready_for_review", "agent")
    app.current_run_id = approval.fill_run_id
    await db.commit()


async def test_approving_needs_the_reviewed_hash_and_an_explicit_confirmation(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h, app_id = await _ready(api, db)
    url = f"/api/v1/applications/{app_id}/approve"
    r = await api.post(url, json={"payload_hash": "b" * 64, "confirm": True}, headers=h)
    assert r.status_code == 409 and "changed since you opened it" in r.json()["detail"]
    r = await api.post(url, json={"payload_hash": HASH, "confirm": False}, headers=h)
    assert r.status_code == 422
    r = await api.post(url, json={"payload_hash": HASH}, headers=h)
    assert r.status_code == 422
    assert [c for c in await _commands() if c["cmd"] == "submit"] == []

    d = (await api.get(f"/api/v1/applications/{app_id}")).json()
    assert d["state"] == "ready_for_review" and d["required_gaps"] == [] and d["approval"] is None

    token = await _approve(api, h, app_id)
    d = (await api.get(f"/api/v1/applications/{app_id}")).json()
    assert d["state"] == "approved" and d["approval"]["outcome"] == "pending"
    assert d["deletable"] is False and d["steps"]  # the approved pages are still shown
    approval = await guard.latest_approval(db, app_id)
    assert approval is not None
    # Only the token's hash is stored, and it expires within minutes.
    assert approval.token_hash == hashlib.sha256(token.encode()).hexdigest() != token
    assert timedelta(0) < approval.expires_at - datetime.now(UTC) <= timedelta(minutes=5)
    assert approval.payload_hash == HASH and approval.redeemed_at is None
    # A second approval while one is pending: refused.
    r = await api.post(url, json={"payload_hash": HASH, "confirm": True}, headers=h)
    assert r.status_code == 409
    actions_logged = (await db.execute(select(AuditLog.action))).scalars().all()
    assert "application.approved" in actions_logged


async def test_incomplete_forms_and_real_sites_cannot_be_approved(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h, app_id = await _ready(api, db, complete=False)
    d = (await api.get(f"/api/v1/applications/{app_id}")).json()
    assert d["required_gaps"] == ["Declaration"]
    body = {"payload_hash": HASH, "confirm": True}
    r = await api.post(f"/api/v1/applications/{app_id}/approve", json=body, headers=h)
    assert r.status_code == 409 and "Declaration" in r.json()["detail"]

    h, app_id = await _ready(api, db, "b@example.com")
    await db.execute(
        update(Application)
        .where(Application.id == app_id)
        .values(apply_url="https://careers.example.com/apply/1")
    )
    await db.commit()
    r = await api.post(f"/api/v1/applications/{app_id}/approve", json=body, headers=h)
    assert r.status_code == 409 and "mock practice sites" in r.json()["detail"]
    assert [c for c in await _commands() if c["cmd"] == "submit"] == []


async def test_the_token_is_single_use_and_checked(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h, app_id = await _ready(api, db)

    # Wrong token: refused, and the approval is used up.
    token = await _approve(api, h, app_id)
    approval = await _submitting(db, app_id)
    with pytest.raises(guard.GuardError) as e:
        await guard.redeem(approval.id, "not-the-token", HASH)
    assert e.value.reason == "invalid"
    with pytest.raises(guard.GuardError) as e:
        await guard.redeem(approval.id, token, HASH)
    assert e.value.reason == "invalid" and "already used" in str(e.value)

    # Expired.
    await _back_to_review(db, app_id)
    token = await _approve(api, h, app_id)
    approval = await _submitting(db, app_id)
    past = datetime.now(UTC) - timedelta(seconds=1)
    await db.execute(update(Approval).where(Approval.id == approval.id).values(expires_at=past))
    await db.commit()
    with pytest.raises(guard.GuardError) as e:
        await guard.redeem(approval.id, token, HASH)
    assert e.value.reason == "expired"

    # The form filled again hashes differently: nothing may be submitted.
    await _back_to_review(db, app_id)
    token = await _approve(api, h, app_id)
    approval = await _submitting(db, app_id)
    with pytest.raises(guard.GuardError) as e:
        await guard.redeem(approval.id, token, "c" * 64)
    assert e.value.reason == "mismatch"

    # Not being submitted any more (e.g. the user withdrew it meanwhile).
    await _back_to_review(db, app_id)
    token = await _approve(api, h, app_id)
    approval = await guard.latest_approval(db, app_id)
    assert approval is not None
    with pytest.raises(guard.GuardError) as e:
        await guard.redeem(approval.id, token, HASH)
    assert e.value.reason == "state"

    db.expire_all()
    outcomes = (
        (await db.execute(select(Approval.outcome).order_by(Approval.created_at))).scalars().all()
    )
    assert outcomes == ["invalid", "expired", "mismatch", "invalid"]
    refused = (
        (await db.execute(select(AuditLog).where(AuditLog.action == "application.submit_refused")))
        .scalars()
        .all()
    )
    assert len(refused) == 4

    # The right token, unexpired, same hash, while submitting: a permit, for that hash, once.
    await db.execute(update(Application).where(Application.id == app_id).values(state="approved"))
    await db.commit()
    await _back_to_review(db, app_id)
    token = await _approve(api, h, app_id)
    approval = await _submitting(db, app_id)
    permit = await guard.redeem(approval.id, token, HASH)
    with pytest.raises(PermitError):
        permit.consume("c" * 64)
    permit.consume(HASH)
    with pytest.raises(PermitError):
        permit.consume(HASH)
    with pytest.raises(guard.GuardError):
        await guard.redeem(approval.id, token, HASH)


async def test_a_permit_cannot_be_forged() -> None:
    with pytest.raises(PermitError):
        SubmitPermit(uuid.uuid4(), HASH, object())
    button = Button(text="Submit", type="submit", in_form=True, locator="#s")
    with pytest.raises(actions.ActionRefusedError):
        await actions.press_submit(None, GENERIC, button, object(), HASH)  # type: ignore[arg-type]


async def test_reject_and_delete_rules_and_privacy(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h, app_id = await _ready(api, db)
    base = f"/api/v1/applications/{app_id}"
    other = await _sign_in(api, "b@example.com")
    body = {"payload_hash": HASH, "confirm": True}
    assert (await api.post(f"{base}/approve", json=body, headers=other)).status_code == 404
    assert (await api.post(f"{base}/reject", headers=other)).status_code == 404

    h = await _sign_in(api, "a@example.com")
    await _approve(api, h, app_id)
    r = await api.delete(base, headers=h)
    assert r.status_code == 409 and "stays in your history" in r.json()["detail"]
    assert (await api.post(f"{base}/reject", headers=h)).status_code == 409  # not in review

    await _back_to_review(db, app_id)
    r = await api.post(f"{base}/reject", headers=h)
    assert r.status_code == 200 and r.json()["state"] == "rejected_by_user"
    assert (await api.post(f"{base}/approve", json=body, headers=h)).status_code == 409
    assert (await api.post(f"{base}/fill", headers=h)).status_code == 409
    actions_logged = (await db.execute(select(AuditLog.action))).scalars().all()
    assert "application.rejected_by_user" in actions_logged
    assert (await api.delete(base, headers=h)).status_code == 204
