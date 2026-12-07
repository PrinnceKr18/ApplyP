"""Tailored resumes, cover letters, form questions and the answer bank against the real
database. The LLM is a fake that cites the profile's facts by reading the prompt."""

import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_task_dispatcher
from app.api.v1.generated import get_doc_gateway
from app.db.models.audit import AuditLog
from app.db.models.generated import AnswerBankEntry, GeneratedDocument
from app.db.models.jobs import Company, Job
from app.discovery.normalize import fingerprint
from app.documents.cover_letter import XCoverLetter, XParagraph, XSentence
from app.documents.questions import XAnswer
from app.documents.tailor import XEntry, XLine, XTailoredResume
from app.llm.base import LLMResult, LLMUnavailableError
from app.llm.gateway import LLMGateway
from app.main import create_app
from app.matching.requirements import XRequirements
from app.services import generated as docs

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"
JD = (
    "Backend Intern at Acme Labs. Must know Python and FastAPI. Nice to have: Docker.\n"
    "You will build internal APIs used by our operations team."
)


def _profile_doc() -> dict[str, Any]:
    return {
        "personal": {"full_name": "Asha Verma", "email": "asha@example.com", "phone": "9876543210"},
        "summary": "Final-year B.Tech student who enjoys backend work.",
        "education": [
            {"degree": "B.Tech", "branch": "CSE", "institution": "Example Institute",
             "graduation_year": 2026}
        ],
        "experience": [
            {
                "role": "Software Intern",
                "organization": "Initech",
                "description": "- Designed a landing page in Figma\n"
                "- Built a REST API in Python and FastAPI serving 3 internal teams",
            }
        ],
        "projects": [
            {
                "name": "ChatRoom",
                "description": "Real-time chat app built with React and Node.js.",
                "technologies": ["React", "Node.js"],
            }
        ],
        "skills": {"programming_languages": ["Python"], "web_backend": ["FastAPI"]},
    }  # fmt: skip


def _ref(prompt: str, starts: str) -> str:
    m = re.search(rf"(F\d+): {re.escape(starts)}", prompt)
    assert m, starts
    return m.group(1)


class FakeProvider:
    """Answers every M5 schema with one faithful and one fabricated item."""

    name, model = "fake", "fake-model"

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.error: Exception | None = None
        self.sensitive_answer = False

    async def generate_structured(
        self, *, system: str, user: str, schema: type[BaseModel], **_: Any
    ) -> LLMResult[Any]:
        self.prompts.append(user)
        if self.error:
            raise self.error
        value: BaseModel
        if schema is XRequirements:
            value = XRequirements(
                required_skills=["Python", "FastAPI"],
                preferred_skills=["Docker"],
                min_years_experience=0,
                max_years_experience=None,
                degree_levels=[],
                fields_of_study=[],
                graduation_year_min=None,
                graduation_year_max=None,
                eligibility_notes=[],
                responsibilities=[],
            )
        elif schema is XTailoredResume:
            api = _ref(user, "Built a REST API")
            value = XTailoredResume(
                summary=[],
                skills=["FastAPI", "Python", "Kubernetes"],
                experience=[
                    XEntry(
                        ref="E1",
                        lines=[
                            XLine(text="Built a Python and FastAPI REST API for 3 internal teams",
                                  fact_refs=[api]),
                            XLine(text="Built a REST API in Python at Google serving 50 teams",
                                  fact_refs=[api]),
                        ],
                    )
                ],
                projects=[],
            )  # fmt: skip
        elif schema is XCoverLetter:
            api = _ref(user, "Built a REST API")
            value = XCoverLetter(
                paragraphs=[
                    XParagraph(
                        sentences=[
                            XSentence(text="I built a REST API in Python and FastAPI.",
                                      fact_refs=[api], job_quote=None),
                            XSentence(text="I have 3 years of Docker experience.",
                                      fact_refs=[api], job_quote=None),
                        ]
                    )
                ]
            )  # fmt: skip
        elif schema is XAnswer:
            chat = _ref(user, "Real-time chat app")
            value = XAnswer(
                is_sensitive=self.sensitive_answer,
                cannot_answer=False,
                sentences=[
                    XSentence(text="I built a real-time chat app with React and Node.js.",
                              fact_refs=[chat], job_quote=None)
                ],
            )  # fmt: skip
        else:
            raise AssertionError(schema)
        return LLMResult(value, "fake", "fake-model", 1, 1)


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def gateway(provider: FakeProvider) -> LLMGateway:
    return LLMGateway([provider])  # type: ignore[list-item]


@pytest.fixture
def box(gateway: LLMGateway) -> dict[str, LLMGateway | None]:
    return {"gateway": gateway}


@pytest.fixture
def dispatched() -> list[tuple[str, uuid.UUID]]:
    return []


@pytest.fixture
async def api(
    box: dict[str, LLMGateway | None], dispatched: list[tuple[str, uuid.UUID]]
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_doc_gateway] = lambda: box["gateway"]
    app.dependency_overrides[get_task_dispatcher] = lambda: lambda t, u: dispatched.append((t, u))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _sign_in(c: httpx.AsyncClient, email: str) -> dict[str, str]:
    c.cookies.clear()
    r = await c.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "accept_privacy_notice": True},
    )
    if r.status_code == 409:
        r = await c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code in (200, 201), r.text
    return {"X-CSRF-Token": r.json()["csrf_token"]}


async def _save_profile(c: httpx.AsyncClient, h: dict[str, str], doc: dict[str, Any]) -> None:
    current = await c.get("/api/v1/profile")
    revision = current.json()["revision"] if current.status_code == 200 else 0
    r = await c.put(
        "/api/v1/profile", json={"expected_revision": revision, "profile": doc}, headers=h
    )
    assert r.status_code == 200, r.text


async def _job(db: AsyncSession) -> uuid.UUID:
    comp = Company(name="Acme Labs", normalized_name=f"acme-{uuid.uuid4().hex[:8]}")
    db.add(comp)
    await db.flush()
    now = datetime.now(UTC)
    job = Job(
        company_id=comp.id,
        title="Backend Intern",
        normalized_title="backend intern",
        location_raw="Bengaluru",
        locations=["Bengaluru"],
        remote_type="onsite",
        employment_type="internship",
        description_text=JD,
        ats_type="greenhouse",
        first_seen_at=now,
        last_seen_at=now,
        status="open",
        fingerprint=fingerprint(f"acme{uuid.uuid4()}", "Backend Intern", ["Bengaluru"]),
    )
    db.add(job)
    await db.commit()
    return job.id


async def _request(
    c: httpx.AsyncClient, h: dict[str, str], job_id: uuid.UUID, kind: str
) -> uuid.UUID:
    r = await c.post(f"/api/v1/jobs/{job_id}/documents", json={"kind": kind}, headers=h)
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "queued"
    return uuid.UUID(r.json()["id"])


async def test_tailored_resume_review_approve_and_download(
    api: httpx.AsyncClient,
    db: AsyncSession,
    gateway: LLMGateway,
    provider: FakeProvider,
    dispatched: list[tuple[str, uuid.UUID]],
) -> None:
    h = await _sign_in(api, "a@example.com")
    job_id = await _job(db)
    no_profile = await api.post(
        f"/api/v1/jobs/{job_id}/documents", json={"kind": "resume"}, headers=h
    )
    assert no_profile.status_code == 409
    await _save_profile(api, h, _profile_doc())
    doc_id = await _request(api, h, job_id, "resume")
    assert ("documents.generate", doc_id) in dispatched

    # Not downloadable or approvable before it is written.
    assert (await api.get(f"/api/v1/generated-documents/{doc_id}/file")).status_code == 409
    approve = f"/api/v1/generated-documents/{doc_id}/approve"
    assert (await api.post(approve, headers=h)).status_code == 409

    await docs.generate(db, doc_id, gateway)
    d = (await api.get(f"/api/v1/generated-documents/{doc_id}")).json()
    assert d["status"] == "draft" and d["mode"] == "ai"
    exp = d["content"]["experience"]
    assert [line["text"] for line in exp[0]["lines"]] == [
        "Built a Python and FastAPI REST API for 3 internal teams"
    ]
    # Titles and organizations come from the profile, not the LLM.
    assert (exp[0]["role"], exp[0]["organization"]) == ("Software Intern", "Initech")
    assert d["content"]["skills"] == ["FastAPI", "Python"]
    violations = d["report"]["violations"]
    problems = " ".join(" ".join(v["problems"]) for v in violations)
    assert "Kubernetes" in {v["text"] for v in violations}
    assert "Google" in problems and "50" in problems
    assert d["report"]["rounds"] == 2
    # Every cited fact resolves, and the original resume is there to compare.
    cited = exp[0]["lines"][0]["fact_ids"][0]
    assert d["citations"][cited]["text"].startswith("Built a REST API")
    assert d["original"]["experience"][0]["lines"]
    assert d["missing_facts"] == [] and d["profile_changed"] is False
    # The job posting went to the LLM as untrusted content; personal details never did.
    tailor_prompt = provider.prompts[-1]
    assert "<untrusted_content>" in tailor_prompt
    assert "Asha" not in tailor_prompt and "9876543210" not in tailor_prompt

    r = await api.post(approve, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    pdf = await api.get(f"/api/v1/generated-documents/{doc_id}/file?format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf"
    assert "attachment" in pdf.headers["content-disposition"]
    docx = await api.get(f"/api/v1/generated-documents/{doc_id}/file?format=docx")
    assert docx.status_code == 200 and docx.content[:2] == b"PK"

    actions = (
        await db.execute(select(AuditLog.action).where(AuditLog.entity_id == str(doc_id)))
    ).scalars()
    assert {"document.requested", "document.approved"} <= set(actions)

    listed = (await api.get(f"/api/v1/generated-documents?job_id={job_id}")).json()
    assert [x["id"] for x in listed] == [str(doc_id)]
    assert (await api.delete(f"/api/v1/generated-documents/{doc_id}", headers=h)).status_code == 204
    assert (await api.get(f"/api/v1/generated-documents/{doc_id}")).status_code == 404


async def test_resume_without_an_llm_uses_the_profile_lines_verbatim(
    api: httpx.AsyncClient, db: AsyncSession, provider: FakeProvider
) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())
    job_id = await _job(db)
    doc_id = await _request(api, h, job_id, "resume")
    await docs.generate(db, doc_id, None)
    d = (await api.get(f"/api/v1/generated-documents/{doc_id}")).json()
    assert d["status"] == "draft" and d["mode"] == "rules"
    lines = [line["text"] for line in d["content"]["experience"][0]["lines"]]
    assert lines[0] == "Built a REST API in Python and FastAPI serving 3 internal teams"
    assert provider.prompts == []

    # A profile edit that removes a cited line blocks approval.
    changed = _profile_doc()
    changed["experience"][0]["description"] = "- Designed a landing page in Figma"
    await _save_profile(api, h, changed)
    d = (await api.get(f"/api/v1/generated-documents/{doc_id}")).json()
    assert d["profile_changed"] is True and d["missing_facts"]
    r = await api.post(f"/api/v1/generated-documents/{doc_id}/approve", headers=h)
    assert r.status_code == 409


async def test_cover_letter(
    api: httpx.AsyncClient, db: AsyncSession, gateway: LLMGateway, provider: FakeProvider
) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())
    job_id = await _job(db)

    no_ai = await _request(api, h, job_id, "cover_letter")
    await docs.generate(db, no_ai, None)
    d = (await api.get(f"/api/v1/generated-documents/{no_ai}")).json()
    assert d["status"] == "failed" and "AI provider" in d["error"]

    doc_id = await _request(api, h, job_id, "cover_letter")
    await docs.generate(db, doc_id, gateway)
    d = (await api.get(f"/api/v1/generated-documents/{doc_id}")).json()
    assert d["status"] == "draft"
    texts = [s["text"] for p in d["content"]["paragraphs"] for s in p]
    assert "I am writing to apply for the Backend Intern role at Acme Labs." in texts
    assert "I built a REST API in Python and FastAPI." in texts
    assert not any("Docker" in t for t in texts)
    assert d["report"]["rounds"] == 2  # regenerated once with the problems, then dropped

    provider.error = LLMUnavailableError("down")
    down = await _request(api, h, job_id, "cover_letter")
    await docs.generate(db, down, gateway)
    d = (await api.get(f"/api/v1/generated-documents/{down}")).json()
    assert d["status"] == "failed" and "couldn't write" in d["error"]


async def test_documents_are_private(api: httpx.AsyncClient, db: AsyncSession) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())
    job_id = await _job(db)
    doc_id = await _request(api, h, job_id, "resume")
    await docs.generate(db, doc_id, None)

    other = await _sign_in(api, "b@example.com")
    await _save_profile(api, other, _profile_doc())
    assert (await api.get(f"/api/v1/generated-documents/{doc_id}")).status_code == 404
    assert (await api.get("/api/v1/generated-documents")).json() == []
    path = f"/api/v1/generated-documents/{doc_id}"
    assert (await api.post(f"{path}/approve", headers=other)).status_code == 404
    assert (await api.get(f"{path}/file")).status_code == 404
    assert (await api.delete(path, headers=other)).status_code == 404


async def test_questions_and_the_answer_bank(
    api: httpx.AsyncClient,
    db: AsyncSession,
    box: dict[str, LLMGateway | None],
    provider: FakeProvider,
) -> None:
    h = await _sign_in(api, "a@example.com")
    ask = "/api/v1/questions/answer"
    assert (
        await api.post(ask, json={"question": "Describe a project"}, headers=h)
    ).status_code == 409  # noqa: E501
    await _save_profile(api, h, _profile_doc())
    job_id = await _job(db)

    # Sensitive questions are never sent to the LLM, and never guessed.
    for q in (
        "What is your expected CTC?",
        "What is your notice period?",
        "Gender",
        "Do you require visa sponsorship?",
        "Have you ever been convicted of a crime?",
    ):
        r = (await api.post(ask, json={"question": q}, headers=h)).json()
        assert (r["status"], r["sensitive"], r["answer"]) == ("needs_you", True, None), q
    assert provider.prompts == []  # fmt: skip

    # Others are drafted from the profile, each sentence citing its facts.
    r = await api.post(
        ask, json={"question": "Describe a project you built", "job_id": str(job_id)}, headers=h
    )
    a = r.json()
    assert (a["status"], a["source"], a["category"]) == ("answered", "ai", "project_experience")
    assert a["sentences"][0]["facts"][0]["text"].startswith("Real-time chat app")
    assert "<question>" in provider.prompts[-1] and "Asha" not in provider.prompts[-1]

    # The model can still flag a question as sensitive.
    provider.sensitive_answer = True
    r = (await api.post(ask, json={"question": "Tell us about yourself"}, headers=h)).json()
    assert r["status"] == "needs_you" and r["sensitive"] is True
    provider.sensitive_answer = False

    box["gateway"] = None
    r = (await api.post(ask, json={"question": "Describe a project"}, headers=h)).json()
    assert r["status"] == "needs_you" and "No AI provider" in r["note"]

    # Saved answers: encrypted at rest, offered for the same question, private.
    saved = await api.post(
        "/api/v1/answers",
        json={"question": "What is your notice period?", "answer": "I can join immediately."},
        headers=h,
    )
    assert saved.status_code == 201, saved.text
    entry = saved.json()
    assert entry["category"] == "notice_availability" and entry["is_sensitive"] is True
    row = (await db.execute(select(AnswerBankEntry))).scalar_one()
    assert "immediately" not in row.answer_encrypted

    r = (await api.post(ask, json={"question": "What's your notice period"}, headers=h)).json()
    assert (r["status"], r["source"], r["answer"]) == (
        "answered",
        "answer_bank",
        "I can join immediately.",
    )
    # Saving the same question again replaces the answer.
    again = await api.post(
        "/api/v1/answers",
        json={"question": "What is your notice period?", "answer": "30 days."},
        headers=h,
    )
    assert again.json()["id"] == entry["id"]
    put = await api.put(
        f"/api/v1/answers/{entry['id']}",
        json={"question": "What is your notice period?", "answer": "15 days."},
        headers=h,
    )
    assert put.status_code == 200
    listed = (await api.get("/api/v1/answers")).json()
    assert [(x["question"], x["answer"]) for x in listed] == [
        ("What is your notice period?", "15 days.")
    ]

    other = await _sign_in(api, "b@example.com")
    await _save_profile(api, other, _profile_doc())
    assert (await api.get("/api/v1/answers")).json() == []
    r = (
        await api.post(ask, json={"question": "What is your notice period?"}, headers=other)
    ).json()  # noqa: E501
    assert r["status"] == "needs_you"
    assert (await api.delete(f"/api/v1/answers/{entry['id']}", headers=other)).status_code == 404
    body = {"question": "What is your notice period?", "answer": "x"}
    assert (
        await api.put(f"/api/v1/answers/{entry['id']}", json=body, headers=other)
    ).status_code == 404

    h = await _sign_in(api, "a@example.com")
    assert (await api.delete(f"/api/v1/answers/{entry['id']}", headers=h)).status_code == 204
    assert (await api.get("/api/v1/answers")).json() == []


async def test_a_lost_task_shows_as_failed(api: httpx.AsyncClient, db: AsyncSession) -> None:
    h = await _sign_in(api, "a@example.com")
    await _save_profile(api, h, _profile_doc())
    doc_id = await _request(api, h, await _job(db), "resume")
    await db.execute(
        update(GeneratedDocument)
        .where(GeneratedDocument.id == doc_id)
        .values(status="generating", updated_at=datetime.now(UTC) - timedelta(hours=1))
    )
    await db.commit()
    d = (await api.get(f"/api/v1/generated-documents/{doc_id}")).json()
    assert d["status"] == "failed" and "too long" in d["error"]
