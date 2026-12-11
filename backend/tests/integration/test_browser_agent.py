"""The browser agent end to end on the mock sites, with a real (headless) Chromium.

Chromium runs in the browser image, so run these there (see the README, "Testing"):
they skip where Playwright's Chromium can't start. No LLM is configured, so free-text
questions are left for the user, as they would be with the provider down."""

import importlib.util
import threading
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_task_dispatcher
from app.api.v1.generated import get_doc_gateway
from app.browser import actions
from app.browser.service import Agent
from app.core.config import get_settings
from app.db.models.applications import AgentRun, Application, HumanIntervention
from app.db.models.user import User
from app.main import create_app
from app.services import applications as apps
from app.services import generated as docs
from tests.integration.test_documents import _profile_doc, _save_profile, _sign_in

pytestmark = pytest.mark.integration

SITES = Path(__file__).resolve().parents[3] / "mock-sites"


def mock_server() -> Any:
    """The mock sites' own server module (it records submissions: field names only)."""
    spec = importlib.util.spec_from_file_location("mock_sites_server", SITES / "server.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MOCK = mock_server()


@pytest.fixture(scope="module")
def sites() -> Iterator[str]:
    server = MOCK.serve(0, "127.0.0.1")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(autouse=True)
def _no_submissions_yet() -> None:
    MOCK.SUBMISSIONS.clear()


@pytest.fixture
async def pw(sites: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    playwright = pytest.importorskip("playwright.async_api")
    monkeypatch.setenv("APPLYP_MOCK_SITES_URL", sites)
    monkeypatch.setenv("APPLYP_BROWSER_ALLOWED_HOSTS", '["127.0.0.1"]')
    monkeypatch.setenv("APPLYP_BROWSER_HEADLESS", "true")
    monkeypatch.setenv("APPLYP_STORAGE_DIR", "/tmp/applyp-test-storage")  # noqa: S108
    for key in ("GROQ_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(key, "")
    get_settings.cache_clear()
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch(headless=True)
        except Exception as exc:  # noqa: BLE001
            pytest.skip(
                f"Chromium can't start here ({type(exc).__name__}); run in the browser image"
            )
        await browser.close()
        yield p


@pytest.fixture
async def api() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_doc_gateway] = lambda: None
    app.dependency_overrides[get_task_dispatcher] = lambda: lambda t, u: None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _started(
    c: httpx.AsyncClient, db: AsyncSession, mock_id: str
) -> tuple[uuid.UUID, uuid.UUID]:
    """A signed-in user with a profile and an approved resume; the agent asked to fill."""
    h = await _sign_in(c, "a@example.com")
    await _save_profile(c, h, _profile_doc())
    r = await c.post("/api/v1/applications/practice", json={"mock_id": mock_id}, headers=h)
    assert r.status_code == 201, r.text
    a = r.json()
    r = await c.post(f"/api/v1/jobs/{a['job_id']}/documents", json={"kind": "resume"}, headers=h)
    doc_id = uuid.UUID(r.json()["id"])
    await docs.generate(db, doc_id, None)
    assert (
        await c.post(f"/api/v1/generated-documents/{doc_id}/approve", headers=h)
    ).status_code == 200
    r = await c.post(f"/api/v1/applications/{a['id']}/fill", headers=h)
    assert r.status_code == 202, r.text
    return uuid.UUID(a["id"]), uuid.UUID(r.json()["run"]["id"])


async def _state(
    db: AsyncSession, app_id: uuid.UUID
) -> tuple[Application, AgentRun, HumanIntervention | None]:
    db.expire_all()
    app = await db.get(Application, app_id)
    assert app is not None
    run = await apps.current_run(db, app)
    assert run is not None
    return app, run, await apps.open_intervention(db, run)


def _answer(field: dict[str, Any]) -> str:
    """What a user might type for a field the agent left for them."""
    if field["type"] == "checkbox":
        return "yes"  # the user ticks the declaration themselves, in ApplyP
    options: list[str] = [
        o for o in field.get("options", []) if o and not o.lower().startswith("select")
    ]
    if options:
        return next((o for o in options if o.lower() in ("no", "prefer not to say")), options[0])
    return {"expected_ctc": "6", "current_ctc": "0", "notice_period": "Immediately"}.get(
        field["key"], "I enjoy building reliable backend services."
    )


async def test_pauses_for_answers_then_stops_before_submitting(
    pw: Any, api: httpx.AsyncClient, db: AsyncSession
) -> None:
    app_id, run_id = await _started(api, db, "kestrel-sde")
    agent = Agent(pw)
    await agent.start(run_id)

    for _ in range(5):  # each pause: answer what's asked, then resume
        app, run, iv = await _state(db, app_id)
        if app.state != "waiting_human":
            break
        assert iv is not None and iv.reason == "missing_answer", (
            iv and iv.reason,
            iv and iv.detail,
        )
        assert run.status == "waiting_human" and agent.sessions[run_id].page is not None
        user = await db.get(User, app.user_id)
        assert user is not None
        answers = [
            {
                "field_ref": f["ref"],
                "question": f["label"],
                "field_key": f["key"],
                "answer": _answer(f),
            }
            for f in iv.fields
        ]
        await apps.save_answers(db, user, app_id, answers)
        await agent.resume(run_id)

    app, run, iv = await _state(db, app_id)
    assert app.state == "ready_for_review", (app.state, run.error_code, run.error_detail)
    assert run.status == "succeeded" and iv is None and app.payload_hash
    assert run_id not in agent.sessions  # the browser was closed

    user = await db.get(User, app.user_id)
    assert user is not None
    steps = await apps.snapshots(db, user, app)
    assert len(steps) == 3 and steps[-1]["has_screenshot"]
    fields = {f["key"]: f for s in steps for f in s["fields"]}
    assert fields["full_name"]["status"] == "filled" and fields["full_name"]["source"] == "profile"
    assert fields["resume_upload"]["status"] == "filled" and fields["resume_upload"]["verified"]
    assert fields["expected_ctc"]["source"] == "user"
    # Never answered by the agent; never ticked for the user.
    # Ticked only because the user ticked it when the agent asked.
    assert fields["declaration"]["status"] == "filled" and fields["declaration"]["source"] == "user"
    assert fields["reservation_category"]["source"] in ("user", "none")
    assert MOCK.SUBMISSIONS == []  # filling never submits


async def test_greenhouse_style_form_leaves_sensitive_and_consent_fields(
    pw: Any, api: httpx.AsyncClient, db: AsyncSession
) -> None:
    app_id, run_id = await _started(api, db, "acme-backend-intern")
    agent = Agent(pw)
    await agent.start(run_id)
    app, run, iv = await _state(db, app_id)
    user = await db.get(User, app.user_id)
    assert user is not None
    steps = await apps.snapshots(db, user, app)
    by_key = {f["key"]: f for f in steps[0]["fields"]}
    assert by_key["first_name"]["display"] == "Asha" and by_key["email"]["verified"]
    for key in ("eeo_gender", "eeo_race", "eeo_veteran", "eeo_disability"):
        if key in by_key:
            assert by_key[key]["status"] in ("left_for_user", "needs_user"), key
            assert by_key[key]["display"] == ""
    assert by_key["consent_data"]["status"] in ("left_for_user", "needs_user")
    # No LLM here, so the required free-text question waits for the user.
    assert app.state == "waiting_human" and iv is not None and iv.reason == "missing_answer"
    page = agent.sessions[run_id].page
    assert "/boards/" in page.url  # still on the form: nothing was submitted
    await agent.cancel(run_id)
    app, run, iv = await _state(db, app_id)
    assert app.state == "docs_review" and run.status == "cancelled" and iv is None
    assert run_id not in agent.sessions


@pytest.mark.parametrize(
    ("mock_id", "reason"), [("zephyr-captcha", "captcha"), ("vega-login", "login")]
)
async def test_blockers_pause_for_the_user(
    pw: Any, api: httpx.AsyncClient, db: AsyncSession, mock_id: str, reason: str
) -> None:
    app_id, run_id = await _started(api, db, mock_id)
    agent = Agent(pw)
    await agent.start(run_id)
    app, run, iv = await _state(db, app_id)
    assert app.state == "waiting_human" and run.status == "waiting_human"
    assert iv is not None and iv.reason == reason
    assert agent.sessions[run_id].page is not None  # kept open for the live view
    await agent.cancel(run_id)
    db.expire_all()
    rows = (await db.execute(select(HumanIntervention))).scalars().all()
    assert [r.resolution for r in rows] == ["cancelled"]


async def test_the_browser_only_opens_allowed_hosts(pw: Any, sites: str) -> None:
    allowed = get_settings().browser_allowed_hosts
    browser = await pw.chromium.launch(headless=True)
    try:
        context = await browser.new_context()
        blocked: list[str] = []
        await actions.fence(context, allowed, blocked)
        page = await context.new_page()
        with pytest.raises(actions.ActionRefusedError):
            await actions.goto(page, "http://203.0.113.7/apply", allowed)
        await actions.goto(page, f"{sites}/boards/acme-backend-intern.html", allowed)
        ok = await page.evaluate(
            "() => fetch('http://203.0.113.7/x').then(() => true, () => false)"
        )
        assert ok is False and any("203.0.113.7" in u for u in blocked)
    finally:
        await browser.close()
