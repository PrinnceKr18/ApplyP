import time
from typing import Any

import httpx
import pytest

from app.discovery.http import FetchError, NotFoundError, PoliteClient, RobotsDisallowedError
from app.discovery.import_url import AtsRef, ImportUrlError, parse_job_url


class FakeRedis:
    """The subset of redis.asyncio.Redis PoliteClient uses, with real expiry."""

    def __init__(self) -> None:
        self.data: dict[str, tuple[str, float | None]] = {}

    def _alive(self, key: str) -> bool:
        if key not in self.data:
            return False
        _, exp = self.data[key]
        if exp is not None and exp <= time.monotonic():
            del self.data[key]
            return False
        return True

    async def get(self, key: str) -> str | None:
        return self.data[key][0] if self._alive(key) else None

    async def set(
        self,
        key: str,
        value: str,
        *,
        nx: bool = False,
        px: int | None = None,
        ex: int | None = None,
    ) -> bool:
        if nx and self._alive(key):
            return False
        ttl = px / 1000 if px else ex
        self.data[key] = (value, time.monotonic() + ttl if ttl else None)
        return True

    async def pttl(self, key: str) -> int:
        if not self._alive(key):
            return -2
        _, exp = self.data[key]
        return int((exp - time.monotonic()) * 1000) if exp else -1


def client_for(handler: Any, **kw: Any) -> PoliteClient:
    return PoliteClient(
        FakeRedis(),  # type: ignore[arg-type]
        min_interval_s=kw.pop("min_interval_s", 0.001),
        transport=httpx.MockTransport(handler),
        backoff_base_s=0.001,
        **kw,
    )


def robots(body: str = "", status: int = 200) -> Any:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(status, text=body)
        return httpx.Response(200, json={"ok": True, "ua": req.headers["user-agent"]})

    return handler


async def test_requests_identify_applyp() -> None:
    async with client_for(robots()) as c:
        data = await c.get_json("https://api.example.com/jobs")
    assert data["ua"].startswith("ApplyP/")


@pytest.mark.parametrize(
    ("body", "status", "allowed"),
    [
        ("User-agent: *\nDisallow: /embed/", 200, True),
        ("User-agent: *\nDisallow: /", 200, False),
        ("User-agent: ApplyP\nDisallow: /jobs", 200, False),
        ("", 404, True),  # RFC 9309: no robots file means no rules
        ("", 401, True),
        ("", 503, False),  # server error: stay away
    ],
)
async def test_robots_txt_is_respected(body: str, status: int, allowed: bool) -> None:
    async with client_for(robots(body, status)) as c:
        if allowed:
            assert (await c.get_json("https://api.example.com/jobs"))["ok"]
        else:
            with pytest.raises(RobotsDisallowedError):
                await c.get_json("https://api.example.com/jobs")


async def test_only_https_is_fetched() -> None:
    async with client_for(robots()) as c:
        with pytest.raises(FetchError, match="https"):
            await c.get_json("http://api.example.com/jobs")


async def test_rate_limited_responses_are_retried() -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        calls["n"] += 1
        return httpx.Response(429 if calls["n"] < 3 else 200, json={"ok": True})

    async with client_for(handler) as c:
        assert (await c.get_json("https://api.example.com/jobs"))["ok"]
    assert calls["n"] == 3


async def test_persistent_errors_give_up_with_a_clear_message() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(404 if req.url.path == "/robots.txt" else 500)

    async with client_for(handler, max_attempts=2) as c:
        with pytest.raises(FetchError, match="HTTP 500"):
            await c.get_json("https://api.example.com/jobs")


async def test_missing_posting_is_not_found() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with client_for(handler) as c:
        with pytest.raises(NotFoundError):
            await c.get_json("https://api.example.com/jobs/1")


async def test_requests_to_one_host_are_spaced_out() -> None:
    async with client_for(robots(), min_interval_s=0.2) as c:
        start = time.monotonic()
        for _ in range(3):
            await c.get_json("https://api.example.com/jobs")
        elapsed = time.monotonic() - start
    # robots.txt + 3 requests = 4 slots, each at least 0.2 s apart.
    assert elapsed >= 0.55


async def test_crawl_delay_slows_requests_down() -> None:
    async with client_for(robots("User-agent: *\nCrawl-delay: 1"), min_interval_s=0.01) as c:
        start = time.monotonic()
        await c.get_json("https://api.example.com/a")
        await c.get_json("https://api.example.com/b")
        assert time.monotonic() - start >= 0.25


# ---------- job links ----------


@pytest.mark.parametrize(
    ("url", "ref"),
    [
        (
            "https://boards.greenhouse.io/acme/jobs/4012345?gh_src=x",
            AtsRef("greenhouse", "acme", "4012345"),
        ),
        (
            "https://job-boards.eu.greenhouse.io/groww/jobs/4970739101",
            AtsRef("greenhouse", "groww", "4970739101"),
        ),
        (
            "https://boards.greenhouse.io/embed/job_app?for=acme&token=55",
            AtsRef("greenhouse", "acme", "55"),
        ),
        (
            "https://jobs.lever.co/acme/0B4F5A61-1111-4222-8333-944455556666/apply",
            AtsRef("lever", "acme", "0b4f5a61-1111-4222-8333-944455556666"),
        ),
        (
            "https://jobs.eu.lever.co/acme/0b4f5a61-1111-4222-8333-944455556666",
            AtsRef("lever", "acme", "0b4f5a61-1111-4222-8333-944455556666", "eu"),
        ),
        (
            "https://jobs.ashbyhq.com/acme/9a8b7c6d-1111-4222-8333-944455556666/application",
            AtsRef("ashby", "acme", "9a8b7c6d-1111-4222-8333-944455556666"),
        ),
    ],
)
def test_ats_links_are_recognised(url: str, ref: AtsRef) -> None:
    assert parse_job_url(url) == ref


@pytest.mark.parametrize(
    "url",
    [
        "https://www.linkedin.com/jobs/view/123",
        "https://in.linkedin.com/jobs/view/123",
        "https://www.naukri.com/job-listings-ml-engineer-123",
        "https://in.indeed.com/viewjob?jk=abc",
        "https://wellfound.com/jobs/123",
    ],
)
def test_sites_that_forbid_automation_are_never_fetched(url: str) -> None:
    with pytest.raises(ImportUrlError, match="does not allow automated access"):
        parse_job_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://careers.example.com/jobs/1",
        "ftp://boards.greenhouse.io/acme/jobs/1",
        "not a url",
        "https://evil-greenhouse.io/acme/jobs/1",
    ],
)
def test_other_links_ask_for_pasted_text(url: str) -> None:
    with pytest.raises(ImportUrlError):
        parse_job_url(url)
