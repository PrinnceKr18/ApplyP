"""Discovery runs and the jobs/sources API against real Postgres + Redis, with mocked boards."""

import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import httpx
import httpx2
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.jobs import get_import_client
from app.api.v1.sources import get_run_dispatcher
from app.core.redis import get_redis
from app.db.models.jobs import DiscoveryRun, Job, JobPosting, JobSource
from app.db.models.user import User
from app.discovery.http import PoliteClient
from app.main import create_app
from app.schemas.jobs import SourceCreate
from app.services.discovery import (
    RunInProgressError,
    execute_run,
    schedule_due,
    start_run,
    utcnow,
)
from app.services.sources import sync_sources
from tests.discovery_fixtures import GH_BOARD, LEVER_SITE, gh_board, gh_job, lever_job

pytestmark = pytest.mark.integration
PASSWORD = "correct-horse-battery"


class Boards:
    """Mutable fake job boards served through httpx.MockTransport."""

    def __init__(self) -> None:
        self.greenhouse: list[dict[str, Any]] = [gh_job(1), gh_job(2, "Data Analyst", "Pune")]
        self.lever: list[dict[str, Any]] = [lever_job()]
        self.robots = "User-agent: *\nDisallow: /embed/"
        self.requests: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(str(req.url))
        path = req.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text=self.robots)
        if path == f"/v1/boards/{GH_BOARD}/jobs":
            return httpx.Response(200, json=gh_board(*self.greenhouse))
        if path.startswith(f"/v1/boards/{GH_BOARD}/jobs/"):
            job_id = path.rsplit("/", 1)[1]
            match = [j for j in self.greenhouse if str(j["id"]) == job_id]
            return httpx.Response(200, json=match[0]) if match else httpx.Response(404)
        if path == f"/v0/postings/{LEVER_SITE}":
            return httpx.Response(200, json=self.lever)
        return httpx.Response(404)

    def client(self, interval: float = 0.001) -> PoliteClient:
        return PoliteClient(
            get_redis(),
            min_interval_s=0.001,
            transport=httpx.MockTransport(self.handler),
            backoff_base_s=0.001,
        )


@pytest.fixture(autouse=True)
async def _clear_http_caches() -> None:
    redis = get_redis()
    keys = [k async for k in redis.scan_iter("robots:*")] + [
        k async for k in redis.scan_iter("throttle:*")
    ]
    if keys:
        await redis.delete(*keys)


@pytest.fixture
def boards() -> Boards:
    return Boards()


async def _source(db: AsyncSession, connector: str = "greenhouse") -> JobSource:
    config = (
        {"board": GH_BOARD, "company": "Example Labs"}
        if connector == "greenhouse"
        else {"site": LEVER_SITE, "company": "ExamplePay"}
    )
    await sync_sources(db, [SourceCreate(connector=connector, name=connector, config=config)])
    return (
        await db.execute(select(JobSource).where(JobSource.connector == connector))
    ).scalar_one()


async def _run(db: AsyncSession, source: JobSource, boards: Boards) -> DiscoveryRun:
    run = await start_run(db, source, trigger="manual")
    await execute_run(db, run.id, boards.client)
    await db.refresh(run)
    return run


async def _count(db: AsyncSession, model: Any, *where: Any) -> int:
    return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


# ---------- runs ----------


async def test_rerunning_a_source_adds_nothing(db: AsyncSession, boards: Boards) -> None:
    source = await _source(db)
    first = await _run(db, source, boards)
    assert (first.status, first.fetched, first.created) == ("succeeded", 2, 2)
    second = await _run(db, source, boards)
    assert (second.created, second.merged, second.updated, second.closed) == (0, 0, 0, 0)
    assert await _count(db, Job) == 2 and await _count(db, JobPosting) == 2
    assert any(r.endswith("/robots.txt") for r in boards.requests)


async def test_changes_closures_and_reopening(db: AsyncSession, boards: Boards) -> None:
    source = await _source(db)
    await _run(db, source, boards)

    boards.greenhouse[0]["content"] = "&lt;p&gt;Now 1-3 years of experience.&lt;/p&gt;"
    boards.greenhouse.pop(1)  # the Data Analyst job is taken down
    run = await _run(db, source, boards)
    assert (run.updated, run.closed) == (1, 1)
    closed = (await db.execute(select(Job).where(Job.status == "closed"))).scalar_one()
    assert closed.title == "Data Analyst"
    changed = (await db.execute(select(Job).where(Job.status == "open"))).scalar_one()
    await db.refresh(changed)
    assert (changed.experience_min, changed.experience_max) == (1, 3)

    boards.greenhouse.append(gh_job(2, "Data Analyst", "Pune"))
    run = await _run(db, source, boards)
    assert run.updated == 1 and await _count(db, Job, Job.status == "open") == 2


async def test_an_empty_answer_does_not_close_everything(db: AsyncSession, boards: Boards) -> None:
    source = await _source(db)
    await _run(db, source, boards)
    boards.greenhouse = []
    run = await _run(db, source, boards)
    assert run.status == "succeeded" and run.closed == 0 and "left open" in (run.error or "")
    assert await _count(db, Job, Job.status == "open") == 2


async def test_same_job_on_two_sources_is_stored_once(db: AsyncSession, boards: Boards) -> None:
    gh = await _source(db, "greenhouse")
    lever = await _source(db, "lever")
    boards.lever = [lever_job(title="Machine Learning Engineer", location="Bangalore, India")]
    # Same company on both boards, so the fingerprints can match.
    await db.execute(
        update(JobSource)
        .values(config={"site": LEVER_SITE, "company": "Example Labs"})
        .where(JobSource.id == lever.id)
    )
    await db.commit()
    await db.refresh(lever)

    await _run(db, gh, boards)
    run = await _run(db, lever, boards)
    assert (run.created, run.merged) == (0, 1)
    ml = (
        await db.execute(select(Job).where(Job.title == "Machine Learning Engineer"))
    ).scalar_one()
    assert await _count(db, JobPosting, JobPosting.job_id == ml.id) == 2

    # Taken down from Lever only: the job stays open because Greenhouse still lists it.
    boards.lever = [lever_job("1b4f5a61-1111-4222-8333-944455556666", "Other role")]
    await _run(db, lever, boards)
    await db.refresh(ml)
    assert ml.status == "open"


async def test_robots_disallow_fails_the_run_and_stores_nothing(
    db: AsyncSession, boards: Boards
) -> None:
    boards.robots = "User-agent: *\nDisallow: /v1/"
    source = await _source(db)
    run = await _run(db, source, boards)
    assert run.status == "failed" and "does not allow automated access" in (run.error or "")
    assert await _count(db, Job) == 0
    await db.refresh(source)
    assert source.last_status == "failed"


async def test_one_run_per_source_at_a_time(db: AsyncSession) -> None:
    source = await _source(db)
    await start_run(db, source, trigger="manual")
    with pytest.raises(RunInProgressError):
        await start_run(db, source, trigger="manual")


async def test_scheduler_queues_only_due_sources_and_expires_stuck_runs(db: AsyncSession) -> None:
    due = await _source(db, "greenhouse")
    fresh = await _source(db, "lever")
    fresh.last_run_at = utcnow()
    await db.commit()
    run_ids = await schedule_due(db)
    assert len(run_ids) == 1
    queued = await db.get_one(DiscoveryRun, run_ids[0])
    assert queued.source_id == due.id
    assert await schedule_due(db) == []  # already queued

    await db.execute(update(DiscoveryRun).values(created_at=utcnow() - timedelta(hours=2)))
    await db.commit()
    assert len(await schedule_due(db)) == 1  # stuck run failed, a new one queued
    await db.refresh(queued)
    assert queued.status == "failed"


# ---------- API ----------


@pytest.fixture
def dispatched() -> list[uuid.UUID]:
    return []


@pytest.fixture
async def api(boards: Boards, dispatched: list[uuid.UUID]) -> AsyncIterator[httpx2.AsyncClient]:
    app = create_app()

    async def import_client() -> AsyncIterator[PoliteClient]:
        async with boards.client() as c:
            yield c

    app.dependency_overrides[get_import_client] = import_client
    app.dependency_overrides[get_run_dispatcher] = lambda: dispatched.append
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _sign_in(c: httpx2.AsyncClient, email: str) -> dict[str, str]:
    c.cookies.clear()
    r = await c.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "accept_privacy_notice": True},
    )
    if r.status_code == 409:
        r = await c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    return {"X-CSRF-Token": r.json()["csrf_token"]}


async def test_search_filters(api: httpx2.AsyncClient, db: AsyncSession, boards: Boards) -> None:
    boards.greenhouse = [
        gh_job(1, "Machine Learning Engineer", "Bangalore, India"),
        gh_job(2, "Data Analyst", "Remote - India", "&lt;p&gt;SQL dashboards. 5+ years.&lt;/p&gt;"),
        gh_job(3, "Software Engineering Intern", "Pune, India"),
    ]
    await _run(db, await _source(db), boards)
    await _sign_in(api, "seeker@example.com")

    async def titles(**params: Any) -> list[str]:
        r = await api.get("/api/v1/jobs", params=params)
        assert r.status_code == 200, r.text
        return sorted(i["title"] for i in r.json()["items"])

    assert len(await titles()) == 3
    assert await titles(q="machine learning") == ["Machine Learning Engineer"]
    assert await titles(q="dashboards") == ["Data Analyst"]  # description text
    assert await titles(location="Bengaluru") == ["Machine Learning Engineer"]  # alias
    assert await titles(remote="remote") == ["Data Analyst"]
    assert await titles(employment="internship") == ["Software Engineering Intern"]
    assert "Data Analyst" not in await titles(max_experience_years=2)
    assert await titles(company="example") == await titles()
    page = (await api.get("/api/v1/jobs", params={"page_size": 2, "page": 2})).json()
    assert page["total"] == 3 and len(page["items"]) == 1


async def test_job_detail(api: httpx2.AsyncClient, db: AsyncSession, boards: Boards) -> None:
    await _run(db, await _source(db), boards)
    await _sign_in(api, "seeker@example.com")
    job_id = (await api.get("/api/v1/jobs")).json()["items"][0]["id"]
    detail = (await api.get(f"/api/v1/jobs/{job_id}")).json()
    assert detail["postings"][0]["source_name"] == "greenhouse"
    assert detail["description_html"].startswith("<p>")
    assert (await api.get(f"/api/v1/jobs/{uuid.uuid4()}")).status_code == 404


async def test_pasted_jobs_are_private(api: httpx2.AsyncClient) -> None:
    csrf = await _sign_in(api, "a@example.com")
    body = {
        "title": "AI Intern",
        "company": "Tiny Startup",
        "location": "Remote",
        "description": "We are looking for an AI intern who knows Python and LLM APIs. " * 2,
        "apply_url": "https://tiny.example/careers/ai-intern",
    }
    r = await api.post("/api/v1/jobs/import", json=body, headers=csrf)
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert r.json()["created"] and job["is_private"] and job["employment_type"] == "internship"
    again = await api.post("/api/v1/jobs/import", json=body, headers=csrf)
    assert again.json()["created"] is False and again.json()["job"]["id"] == job["id"]

    await _sign_in(api, "b@example.com")
    assert (await api.get(f"/api/v1/jobs/{job['id']}")).status_code == 404
    assert (await api.get("/api/v1/jobs")).json()["total"] == 0


async def test_importing_links(api: httpx2.AsyncClient, boards: Boards) -> None:
    csrf = await _sign_in(api, "a@example.com")
    url = f"https://boards.greenhouse.io/{GH_BOARD}/jobs/1?gh_src=linkedin"
    r = await api.post("/api/v1/jobs/import", json={"url": url}, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["job"]["is_private"] is False and r.json()["created"]

    blocked = await api.post(
        "/api/v1/jobs/import", json={"url": "https://www.linkedin.com/jobs/view/1"}, headers=csrf
    )
    assert blocked.status_code == 422 and "paste" in blocked.json()["detail"]
    assert not any("linkedin" in u for u in boards.requests)

    gone = await api.post(
        "/api/v1/jobs/import",
        json={"url": f"https://boards.greenhouse.io/{GH_BOARD}/jobs/999"},
        headers=csrf,
    )
    assert gone.status_code == 404

    both = await api.post("/api/v1/jobs/import", json={"url": url, "title": "x"}, headers=csrf)
    assert both.status_code == 422


async def test_sources_need_an_admin_to_change(
    api: httpx2.AsyncClient, db: AsyncSession, dispatched: list[uuid.UUID]
) -> None:
    csrf = await _sign_in(api, "user@example.com")
    body = {"connector": "greenhouse", "name": "Acme", "config": {"board": "acme"}}
    assert (await api.post("/api/v1/sources", json=body, headers=csrf)).status_code == 403
    assert (await api.get("/api/v1/sources")).status_code == 200

    await db.execute(update(User).values(role="admin").where(User.email == "user@example.com"))
    await db.commit()
    r = await api.post("/api/v1/sources", json=body, headers=csrf)
    assert r.status_code == 201, r.text
    source_id = r.json()["id"]
    assert (await api.post("/api/v1/sources", json=body, headers=csrf)).status_code == 409
    bad = {**body, "config": {"board": "../etc"}}
    assert (await api.post("/api/v1/sources", json=bad, headers=csrf)).status_code == 422

    r = await api.patch(f"/api/v1/sources/{source_id}", json={"enabled": False}, headers=csrf)
    assert r.json()["enabled"] is False

    run = await api.post(f"/api/v1/sources/{source_id}/runs", headers=csrf)
    assert run.status_code == 202 and dispatched == [uuid.UUID(run.json()["id"])]
    again = await api.post(f"/api/v1/sources/{source_id}/runs", headers=csrf)
    assert again.status_code == 409
    runs = (await api.get("/api/v1/discovery/runs")).json()
    assert runs[0]["status"] == "queued"
