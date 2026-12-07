"""Resume upload → parse → review → confirm, against the real database, with a fake LLM."""

import uuid
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import BaseModel

from app.api.v1.documents import get_parse_dispatcher
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.llm.base import LLMResult, LLMUnavailableError
from app.llm.gateway import LLMGateway
from app.main import create_app
from app.services.resume import parse_draft
from tests.resume_fixtures import INVENTED_BULLET, docx_bytes, extraction, pdf_bytes

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class FakeProvider:
    name, model = "fake", "fake-model"

    def __init__(self, error: Exception | None = None, *, with_invention: bool = True) -> None:
        self.error, self.with_invention, self.calls = error, with_invention, 0

    async def generate_structured(self, *, schema: type[BaseModel], **_: Any) -> LLMResult[Any]:
        self.calls += 1
        if self.error:
            raise self.error
        return LLMResult(extraction(with_invention=self.with_invention), "fake", "fake-model", 1, 1)


@pytest.fixture
def dispatched() -> list[uuid.UUID]:
    return []


@pytest.fixture
async def app_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dispatched: list[uuid.UUID]
) -> Any:
    monkeypatch.setenv("APPLYP_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("APPLYP_RESUME_PARSES_PER_HOUR", "3")
    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_parse_dispatcher] = lambda: dispatched.append
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _sign_in(client: httpx.AsyncClient, email: str = "riya@example.com") -> str:
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "accept_privacy_notice": True},
    )
    csrf: str = r.json()["csrf_token"]
    return csrf


async def _upload(
    client: httpx.AsyncClient, csrf: str, data: bytes, name: str = "cv.docx", mime: str = DOCX
) -> httpx.Response:
    return await client.post(
        "/api/v1/documents/resume",
        files={"file": (name, data, mime)},
        headers={"X-CSRF-Token": csrf},
    )


async def _run_parse(draft_id: str, provider: FakeProvider) -> None:
    async with get_session_factory()() as db:
        await parse_draft(db, uuid.UUID(draft_id), LLMGateway([provider]))


async def test_full_flow_blocks_invented_content_until_accepted(
    app_client: httpx.AsyncClient, dispatched: list[uuid.UUID], tmp_path: Path
) -> None:
    csrf = await _sign_in(app_client)
    r = await _upload(app_client, csrf, docx_bytes())
    assert r.status_code == 202, r.text
    draft_id = r.json()["draft_id"]
    assert [str(d) for d in dispatched] == [draft_id]

    # Stored file is encrypted at rest.
    stored = next((tmp_path / "storage").rglob("*.bin")).read_bytes()
    assert b"Riya" not in stored and b"word/document.xml" not in stored

    queued = (await app_client.get(f"/api/v1/profile/drafts/{draft_id}")).json()
    assert queued["status"] == "queued" and queued["profile"] is None

    await _run_parse(draft_id, FakeProvider())
    draft = (await app_client.get(f"/api/v1/profile/drafts/{draft_id}")).json()
    assert draft["status"] == "ready"
    assert draft["profile"]["personal"]["full_name"] == "Riya Sharma"
    assert [u["value"] for u in draft["unverified"]] == [INVENTED_BULLET]

    body = {"expected_revision": 0, "profile": draft["profile"], "accept_unverified": []}
    blocked = await app_client.post(
        f"/api/v1/profile/drafts/{draft_id}/confirm", json=body, headers={"X-CSRF-Token": csrf}
    )
    assert blocked.status_code == 422
    assert blocked.json()["detail"]["unverified"][0]["value"] == INVENTED_BULLET
    assert (await app_client.get("/api/v1/profile")).status_code == 404  # nothing saved

    body["accept_unverified"] = draft["unverified"]
    ok = await app_client.post(
        f"/api/v1/profile/drafts/{draft_id}/confirm", json=body, headers={"X-CSRF-Token": csrf}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["revision"] == 1
    facts = {f["text"] for f in (await app_client.get("/api/v1/profile/facts")).json()}
    assert "Reduced average answer latency by 30% with response caching" in facts

    again = await app_client.post(
        f"/api/v1/profile/drafts/{draft_id}/confirm", json=body, headers={"X-CSRF-Token": csrf}
    )
    assert again.status_code == 409


async def test_removing_the_invention_lets_it_save_without_acceptance(
    app_client: httpx.AsyncClient,
) -> None:
    csrf = await _sign_in(app_client)
    draft_id = (await _upload(app_client, csrf, pdf_bytes(), "cv.pdf", "application/pdf")).json()[
        "draft_id"
    ]
    await _run_parse(draft_id, FakeProvider())
    profile = (await app_client.get(f"/api/v1/profile/drafts/{draft_id}")).json()["profile"]
    exp = profile["experience"][0]
    exp["description"] = "\n".join(
        line for line in exp["description"].split("\n") if line != INVENTED_BULLET
    )
    r = await app_client.post(
        f"/api/v1/profile/drafts/{draft_id}/confirm",
        json={"expected_revision": 0, "profile": profile},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text


async def test_llm_failure_marks_draft_failed_with_safe_message(
    app_client: httpx.AsyncClient,
) -> None:
    csrf = await _sign_in(app_client)
    draft_id = (await _upload(app_client, csrf, docx_bytes())).json()["draft_id"]
    await _run_parse(draft_id, FakeProvider(LLMUnavailableError("key rejected")))
    draft = (await app_client.get(f"/api/v1/profile/drafts/{draft_id}")).json()
    assert draft["status"] == "failed"
    assert draft["error"] == "No AI provider is available right now. Try again later."


async def test_unreadable_resume_fails_without_calling_the_llm(
    app_client: httpx.AsyncClient,
) -> None:
    csrf = await _sign_in(app_client)
    draft_id = (await _upload(app_client, csrf, docx_bytes(["Riya"]))).json()["draft_id"]
    provider = FakeProvider()
    await _run_parse(draft_id, provider)
    draft = (await app_client.get(f"/api/v1/profile/drafts/{draft_id}")).json()
    assert draft["status"] == "failed" and "Scanned" in draft["error"]
    assert provider.calls == 0


async def test_upload_validation(
    app_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    csrf = await _sign_in(app_client)
    bad = await _upload(app_client, csrf, b"just some text", "cv.pdf", "application/pdf")
    assert bad.status_code == 415

    monkeypatch.setenv("APPLYP_MAX_UPLOAD_BYTES", "1000")
    get_settings.cache_clear()
    big = await _upload(app_client, csrf, docx_bytes())
    assert big.status_code == 413

    no_csrf = await app_client.post(
        "/api/v1/documents/resume", files={"file": ("cv.docx", docx_bytes(), DOCX)}
    )
    assert no_csrf.status_code == 403


async def test_uploads_are_rate_limited(app_client: httpx.AsyncClient) -> None:
    csrf = await _sign_in(app_client)
    codes = [(await _upload(app_client, csrf, docx_bytes())).status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]  # limit is 3 per hour in this test


async def test_same_file_is_stored_once(app_client: httpx.AsyncClient) -> None:
    csrf = await _sign_in(app_client)
    data = docx_bytes()  # built once: zip entries carry timestamps
    a = (await _upload(app_client, csrf, data)).json()
    b = (await _upload(app_client, csrf, data)).json()
    assert a["document_id"] == b["document_id"] and a["draft_id"] != b["draft_id"]
    docs = (await app_client.get("/api/v1/documents")).json()
    assert len(docs) == 1 and docs[0]["filename"] == "cv.docx"


async def test_other_users_cannot_see_or_confirm_a_draft(app_client: httpx.AsyncClient) -> None:
    csrf = await _sign_in(app_client)
    draft_id = (await _upload(app_client, csrf, docx_bytes())).json()["draft_id"]
    await _run_parse(draft_id, FakeProvider())

    app_client.cookies.clear()
    csrf_b = await _sign_in(app_client, "someone-else@example.com")
    assert (await app_client.get(f"/api/v1/profile/drafts/{draft_id}")).status_code == 404
    r = await app_client.post(
        f"/api/v1/profile/drafts/{draft_id}/confirm",
        json={"expected_revision": 0, "profile": {}},
        headers={"X-CSRF-Token": csrf_b},
    )
    assert r.status_code == 404
    assert (await app_client.get("/api/v1/documents")).json() == []
