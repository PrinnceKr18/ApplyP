"""Tracking (M8): statuses after submitting, "I applied myself", notes, reminders, the tracker,
analytics, CSV, data export, account deletion and the audit page."""

import io
import json
import uuid
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx2 as httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_task_dispatcher
from app.api.v1.generated import get_doc_gateway
from app.core.redis import get_redis
from app.db.models.applications import Application, ApplicationNote, Reminder
from app.db.models.audit import AuditLog
from app.db.models.jobs import Company, Job
from app.db.models.user import User
from app.discovery.normalize import fingerprint
from app.main import create_app
from app.services import applications as apps
from app.services import storage
from app.services.keyring import user_cipher
from tests.integration.test_applications import _practice
from tests.integration.test_documents import PASSWORD, _profile_doc, _save_profile, _sign_in

pytestmark = pytest.mark.integration

API = "/api/v1"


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


async def _job(db: AsyncSession, company: str = "Acme Labs", title: str = "Backend Intern") -> str:
    comp = Company(name=company, normalized_name=f"c-{uuid.uuid4().hex[:8]}")
    db.add(comp)
    await db.flush()
    now = datetime.now(UTC)
    job = Job(
        company_id=comp.id, title=title, normalized_title=title.lower(), location_raw="Pune",
        locations=["Pune"], remote_type="onsite", employment_type="full_time",
        description_text="Python and FastAPI.", apply_url="https://careers.example.com/apply/1",
        ats_type="greenhouse", first_seen_at=now, last_seen_at=now, status="open",
        fingerprint=fingerprint(f"{company}{uuid.uuid4()}", title, ["Pune"]),
    )  # fmt: skip
    db.add(job)
    await db.commit()
    return str(job.id)


async def _applied(api: httpx.AsyncClient, h: dict[str, str], job_id: str, **extra: str) -> dict:  # type: ignore[type-arg]
    r = await api.post(f"{API}/applications/mark-applied", json={"job_id": job_id, **extra},
                       headers=h)  # fmt: skip
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def _status(api: httpx.AsyncClient, h: dict[str, str], app_id: str, state: str) -> int:
    r = await api.post(f"{API}/applications/{app_id}/status", json={"state": state}, headers=h)
    return r.status_code


async def test_statuses_after_submitting_follow_the_state_machine(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h = await _sign_in(api, "a@example.com")
    job = await _job(db)
    # A real employer's job can't be filled by the agent, but an application you made yourself
    # can be tracked: nothing is sent.
    r = await api.post(f"{API}/applications", json={"job_id": job}, headers=h)
    assert r.status_code == 409
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    r = await api.post(f"{API}/applications/mark-applied",
                       json={"job_id": job, "applied_at": future}, headers=h)  # fmt: skip
    assert r.status_code == 409
    a = await _applied(api, h, job)
    assert a["state"] == "submitted" and a["submitted_via"] == "manual" and a["deletable"]
    assert await get_redis().llen(apps.COMMANDS) == 0  # type: ignore[misc]
    r = await api.post(f"{API}/applications/mark-applied", json={"job_id": job}, headers=h)
    assert r.status_code == 409  # already tracked

    assert await _status(api, h, a["id"], "interview") == 200
    assert await _status(api, h, a["id"], "interview") == 409  # already
    assert await _status(api, h, a["id"], "under_review") == 409  # can't go back
    assert await _status(api, h, a["id"], "offer") == 200
    assert await _status(api, h, a["id"], "rejected") == 409  # offer is final
    r = await api.post(f"{API}/applications/{a['id']}/status", json={"state": "submitted"},
                       headers=h)  # fmt: skip
    assert r.status_code == 422  # not a status you record

    # Statuses apply only once the application is sent.
    p = await _practice(api, h, "kestrel-sde")
    assert await _status(api, h, p["id"], "interview") == 409

    titles = [i["title"] for i in (await api.get(f"{API}/applications/{a['id']}/timeline")).json()]
    assert titles[:3] == ["Offer", "Interview", "Submitted"]

    # Someone else's application is invisible.
    h2 = await _sign_in(api, "b@example.com")
    assert await _status(api, h2, a["id"], "rejected") == 404
    assert (await api.get(f"{API}/applications/{a['id']}/timeline")).status_code == 404


async def test_the_agent_can_reach_submitted_only_through_the_guard(db: AsyncSession) -> None:
    app = Application(user_id=uuid.uuid4(), state="docs_review", job_title="x", company="y",
                      apply_url="")  # fmt: skip
    with pytest.raises(apps.ApplicationError):
        await apps.transition(db, app, "submitted", "agent")
    app.state = "submitting"
    await apps.transition(db, app, "submitted", "agent")
    assert app.state == "submitted"


async def test_notes_and_reminders_are_private_and_encrypted(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h = await _sign_in(api, "a@example.com")
    a = await _applied(api, h, await _job(db))
    r = await api.post(f"{API}/applications/{a['id']}/notes",
                       json={"body": "Spoke to Priya, HR: 98765 43210"}, headers=h)  # fmt: skip
    assert r.status_code == 201, r.text
    note_id = r.json()["id"]
    raw = (await db.execute(select(ApplicationNote.body_encrypted))).scalar_one()
    assert "Priya" not in raw and "98765" not in raw

    due = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    later = (datetime.now(UTC) + timedelta(days=7)).isoformat()
    body = {"title": "Follow up with Priya", "due_at": due}
    r = await api.post(f"{API}/applications/{a['id']}/reminders", json=body, headers=h)
    assert r.status_code == 201 and r.json()["due"] is True
    rid = r.json()["id"]
    await api.post(f"{API}/applications/{a['id']}/reminders", json={"due_at": later}, headers=h)
    raw_title = (await db.execute(select(Reminder.title_encrypted))).scalars().first()
    assert raw_title is not None and "Priya" not in raw_title
    r = await api.post(f"{API}/applications/{a['id']}/reminders",
                       json={"due_at": "2020-01-01T00:00:00Z"}, headers=h)  # fmt: skip
    assert r.status_code == 409

    open_ = (await api.get(f"{API}/reminders")).json()
    assert [x["title"] for x in open_] == ["Follow up with Priya", "Follow up"]
    assert (await api.get(f"{API}/tracker/analytics")).json()["reminders_due"] == 1
    assert (await api.get(f"{API}/reminders?within_days=1")).json()[0]["id"] == rid

    # Not yours: 404, and nothing changes.
    h2 = await _sign_in(api, "b@example.com")
    assert (await api.get(f"{API}/applications/{a['id']}/notes")).status_code == 404
    assert (await api.delete(f"{API}/notes/{note_id}", headers=h2)).status_code == 404
    r = await api.patch(f"{API}/reminders/{rid}", json={"done": True}, headers=h2)
    assert r.status_code == 404
    assert (await api.get(f"{API}/reminders")).json() == []

    h = await _sign_in(api, "a@example.com")
    assert (
        await api.patch(f"{API}/reminders/{rid}", json={"done": True}, headers=h)
    ).status_code == 204
    assert [x["title"] for x in (await api.get(f"{API}/reminders")).json()] == ["Follow up"]
    timeline = (await api.get(f"{API}/applications/{a['id']}/timeline")).json()
    assert {"note", "reminder", "status"} <= {i["kind"] for i in timeline}
    assert any(i["detail"] == "Spoke to Priya, HR: 98765 43210" for i in timeline)
    assert (await api.delete(f"{API}/notes/{note_id}", headers=h)).status_code == 204
    assert (await api.get(f"{API}/applications/{a['id']}/notes")).json() == []


async def test_tracker_analytics_and_csv(api: httpx.AsyncClient, db: AsyncSession) -> None:
    h = await _sign_in(api, "a@example.com")
    a = await _applied(api, h, await _job(db, "Acme Labs", "Backend Intern"))
    b = await _applied(api, h, await _job(db, '=HYPERLINK("http://evil")', "Data Analyst"))
    await _practice(api, h, "kestrel-sde")  # started, not sent
    await _status(api, h, a["id"], "under_review")
    await _status(api, h, a["id"], "interview")
    await _status(api, h, b["id"], "rejected")
    await api.post(f"{API}/applications/{a['id']}/notes", json={"body": "secret"}, headers=h)

    rows = (await api.get(f"{API}/tracker")).json()
    assert len(rows) == 3
    sent = (await api.get(f"{API}/tracker?sent=true")).json()
    assert {r["job_title"] for r in sent} == {"Backend Intern", "Data Analyst"}
    assert (await api.get(f"{API}/tracker?q=acme")).json()[0]["notes"] == 1
    assert [r["state"] for r in (await api.get(f"{API}/tracker?state=interview")).json()] == [
        "interview"
    ]
    practice = next(r for r in rows if r["state"] == "docs_review")
    assert practice["source"] == "Practice (mock site)"

    s = (await api.get(f"{API}/tracker/analytics")).json()
    assert (s["total"], s["submitted"], s["responded"], s["interviews"], s["offers"]) == (
        3, 2, 2, 1, 0
    )  # fmt: skip
    assert s["response_rate"] == 1.0 and s["interview_rate"] == 0.5
    assert [f["count"] for f in s["funnel"]] == [3, 2, 2, 2, 1, 0]
    assert sum(w["submitted"] for w in s["weekly"]) == 2 and len(s["weekly"]) == 8
    assert s["median_days_to_response"] is not None

    r = await api.get(f"{API}/tracker/export.csv?sent=true")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0].startswith("Company,Job title") and len(lines) == 3
    assert "'=HYPERLINK" in text and ",=HYPERLINK" not in text  # not a formula in Excel
    assert "secret" not in text  # notes' text stays out of the CSV
    logged = (await db.execute(select(AuditLog.action))).scalars().all()
    assert "tracker.exported" in logged


async def test_export_everything_then_delete_the_account(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())
    a = await _applied(api, h, await _job(db))
    await api.post(f"{API}/applications/{a['id']}/notes", json={"body": "Call back Friday"},
                   headers=h)  # fmt: skip
    user = (await db.execute(select(User).where(User.email == "a@example.com"))).scalar_one()
    user_id = user.id
    key = storage.storage_key(user_id, uuid.uuid4())
    storage.put(key, uuid.uuid4(), b"x", await user_cipher(db, user))
    folder = storage._path(key).parent
    assert folder.is_dir()

    assert (
        await api.post(f"{API}/me/export", json={"password": "nope"}, headers=h)
    ).status_code == 403
    r = await api.post(f"{API}/me/export", json={"password": PASSWORD}, headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"applyp-export/profile.json", "applyp-export/applications.json",
            "applyp-export/audit_log.json"} <= names  # fmt: skip
    assert json.loads(z.read("applyp-export/profile.json"))["profile"]["personal"]["full_name"] == (
        "Asha Verma"
    )
    exported = json.loads(z.read("applyp-export/applications.json"))
    assert exported[0]["notes"][0]["text"] == "Call back Friday"

    other = await _sign_in(api, "b@example.com")
    await _applied(api, other, await _job(db, "Other Co"))
    h = await _sign_in(api, "a@example.com")
    r = await api.post(f"{API}/me/delete", json={"password": PASSWORD, "confirm": "yes"}, headers=h)
    assert r.status_code == 422
    r = await api.post(f"{API}/me/delete", json={"password": "nope", "confirm": "DELETE"},
                       headers=h)  # fmt: skip
    assert r.status_code == 403
    r = await api.post(f"{API}/me/delete", json={"password": PASSWORD, "confirm": "DELETE"},
                       headers=h)  # fmt: skip
    assert r.status_code == 204
    assert (await api.get(f"{API}/auth/me")).status_code == 401
    db.expire_all()
    assert await db.get(User, user_id) is None
    left = (await db.execute(select(Application.user_id))).scalars().all()
    assert user_id not in left and len(left) == 1  # the other user's data stays
    assert (await db.execute(select(ApplicationNote))).scalars().all() == []
    assert not folder.exists()
    entries = (await db.execute(select(AuditLog).where(AuditLog.user_id == user_id))).scalars()
    assert "account.deleted" in {e.action for e in entries}
    r = await api.post(f"{API}/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    assert r.status_code == 401


async def test_audit_page_shows_only_your_entries_and_verifies_the_chain(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    await _sign_in(api, "b@example.com")
    h = await _sign_in(api, "a@example.com")
    await _applied(api, h, await _job(db))
    r = (await api.get(f"{API}/audit?limit=1")).json()
    assert len(r["entries"]) == 1 and r["next_before"] is not None
    assert r["entries"][0]["action"] == "application.marked_applied"
    older = (await api.get(f"{API}/audit?before={r['next_before']}")).json()["entries"]
    mine = [e["action"] for e in r["entries"] + older]
    assert mine.count("auth.register") == 1  # b's registration isn't shown
    chain = (await api.post(f"{API}/audit/verify", headers=h)).json()
    assert chain["ok"] and chain["checked"] >= len(mine)

    r = await api.post(f"{API}/me/sign-out-everywhere", headers=h)
    assert r.status_code == 204
    assert (await api.get(f"{API}/auth/me")).status_code == 401
