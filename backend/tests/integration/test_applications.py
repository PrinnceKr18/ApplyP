"""Applications API against the real database: creating practice applications, the rules for
starting the agent, answers, privacy, and the activity feed. The browser agent itself is not
run here (see test_browser_agent.py); commands it would receive are read from Redis."""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx2 as httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_task_dispatcher
from app.api.v1.generated import get_doc_gateway
from app.core.redis import get_redis
from app.db.models.applications import (
    AgentEvent,
    AgentRun,
    Application,
    ApplicationAnswer,
    HumanIntervention,
)
from app.db.models.user import User
from app.main import create_app
from app.services import applications as apps
from app.services import generated as docs
from tests.integration.test_documents import _job, _profile_doc, _save_profile, _sign_in

pytestmark = pytest.mark.integration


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


async def _commands() -> list[dict[str, str]]:
    raw = await get_redis().lrange(apps.COMMANDS, 0, -1)  # type: ignore[misc]
    return [json.loads(x) for x in raw]


async def _practice(c: httpx.AsyncClient, h: dict[str, str], mock_id: str) -> dict:  # type: ignore[type-arg]
    r = await c.post("/api/v1/applications/practice", json={"mock_id": mock_id}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def _approve_resume(
    c: httpx.AsyncClient, h: dict[str, str], db: AsyncSession, job_id: str
) -> None:
    r = await c.post(f"/api/v1/jobs/{job_id}/documents", json={"kind": "resume"}, headers=h)
    assert r.status_code == 202, r.text
    doc_id = uuid.UUID(r.json()["id"])
    await docs.generate(db, doc_id, None)
    r = await c.post(f"/api/v1/generated-documents/{doc_id}/approve", headers=h)
    assert r.status_code == 200, r.text


async def test_practice_application_and_starting_the_agent(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())

    mocks = (await api.get("/api/v1/applications/mock-jobs")).json()
    assert {m["id"] for m in mocks} >= {"acme-backend-intern", "kestrel-sde", "zephyr-captcha"}
    unknown = {"mock_id": "nope"}
    r = await api.post("/api/v1/applications/practice", json=unknown, headers=h)
    assert r.status_code == 404

    a = await _practice(api, h, "acme-backend-intern")
    assert a["state"] == "docs_review" and a["run"] is None and a["live_view"] is False
    assert a["apply_url"].startswith("http://mock-sites:8090/")
    # The same practice job again: the same application, not a second one.
    assert (await _practice(api, h, "acme-backend-intern"))["id"] == a["id"]

    # No approved resume yet: the agent won't start.
    fill = f"/api/v1/applications/{a['id']}/fill"
    r = await api.post(fill, headers=h)
    assert r.status_code == 409 and "Approve a tailored resume" in r.json()["detail"]
    assert await _commands() == []

    await _approve_resume(api, h, db, a["job_id"])
    r = await api.post(fill, headers=h)
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["state"] == "filling" and d["run"]["status"] == "queued"
    assert d["resume_document_id"] == d["approved_documents"]["resume"]
    assert await _commands() == [{"cmd": "start", "run_id": d["run"]["id"]}]

    # Only one run at a time; resume needs a pause; cancel is passed on.
    assert (await api.post(fill, headers=h)).status_code == 409
    r = await api.post(f"/api/v1/applications/{a['id']}/resume", headers=h)
    assert r.status_code == 409
    assert (await api.post(f"/api/v1/applications/{a['id']}/cancel", headers=h)).status_code == 200
    assert (await _commands())[-1] == {"cmd": "cancel", "run_id": d["run"]["id"]}

    listed = (await api.get("/api/v1/applications")).json()
    assert [x["id"] for x in listed] == [a["id"]]


async def test_real_job_sites_are_refused(api: httpx.AsyncClient, db: AsyncSession) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())
    job_id = await _job(db)
    r = await api.post("/api/v1/applications", json={"job_id": str(job_id)}, headers=h)
    assert r.status_code == 409
    assert "only the mock application sites" in r.json()["detail"]


async def test_a_paused_run_answers_events_and_privacy(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())
    a = await _practice(api, h, "kestrel-sde")
    await _approve_resume(api, h, db, a["job_id"])
    run_id = (await api.post(f"/api/v1/applications/{a['id']}/fill", headers=h)).json()["run"]["id"]

    # What the browser agent records when it pauses for a missing answer.
    run = await db.get(AgentRun, uuid.UUID(run_id))
    assert run is not None
    run.status = "waiting_human"
    app = await db.get(Application, uuid.UUID(a["id"]))
    assert app is not None
    await apps.transition(db, app, "waiting_human", "agent")
    field = {"ref": "ctc", "label": "Expected CTC (LPA)", "key": "expected_ctc", "type": "text",
             "required": True, "note": "Add it to your answer bank or answer here."}  # fmt: skip
    db.add(
        HumanIntervention(
            run_id=run.id,
            application_id=app.id,
            reason="missing_answer",
            detail="1 required question(s) need your answer.",
            fields=[field],
        )
    )
    now = datetime.now(UTC)
    for seq, msg in enumerate(["Opening the application form.", "Step 1: 6 fields."], 1):
        db.add(AgentEvent(run_id=run.id, application_id=app.id, seq=seq, level="info",
                          message=msg, payload={}, created_at=now))  # fmt: skip
    await db.commit()

    d = (await api.get(f"/api/v1/applications/{a['id']}")).json()
    assert d["state"] == "waiting_human" and d["live_view"] is True
    assert d["intervention"]["reason"] == "missing_answer"
    assert d["intervention"]["fields"][0]["ref"] == "ctc"
    events = (await api.get(f"/api/v1/applications/{a['id']}/events?after=1")).json()
    assert [e["message"] for e in events] == ["Step 1: 6 fields."]

    # Answers are stored encrypted and passed on with a resume command.
    body = {"answers": [{"field_ref": "ctc", "question": "Expected CTC (LPA)",
                         "field_key": "expected_ctc", "answer": "6"}]}  # fmt: skip
    r = await api.post(f"/api/v1/applications/{a['id']}/answers", json=body, headers=h)
    assert r.status_code == 200, r.text
    row = (await db.execute(select(ApplicationAnswer))).scalar_one()
    assert "6" != row.answer_encrypted and row.field_key == "expected_ctc"
    user = await db.get(User, app.user_id)
    assert user is not None
    assert await apps.user_answers(db, user, app.id) == {"ctc": "6"}
    assert (await _commands())[-1] == {"cmd": "resume", "run_id": run_id}

    # Another user sees none of it, and the live view needs the owner's session.
    other = await _sign_in(api, "b@example.com")
    base = f"/api/v1/applications/{a['id']}"
    assert (await api.get(base)).status_code == 404
    assert (await api.get(f"{base}/events")).status_code == 404
    assert (await api.post(f"{base}/resume", headers=other)).status_code == 404
    assert (await api.get(f"{base}/live/vnc_lite.html")).status_code == 404
    assert (await api.delete(base, headers=other)).status_code == 404

    h = await _sign_in(api, "a@example.com")
    assert (await api.get(f"{base}/live/etc/passwd")).status_code == 404
    assert (await api.delete(base, headers=h)).status_code == 204
    assert (await api.get(base)).status_code == 404
    assert (await _commands())[-1] == {"cmd": "cancel", "run_id": run_id}
