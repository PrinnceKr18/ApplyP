"""Matching against the real database: scores, caching, recommendations, gaps and privacy.

The embedding model and the LLM are replaced by deterministic fakes."""

import hashlib
import math
import re
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_task_dispatcher
from app.api.v1.matching import get_gateway
from app.db.models.jobs import Company, Job
from app.db.models.matching import JobRequirements
from app.discovery.normalize import fingerprint
from app.llm.base import LLMResult, LLMTransientError
from app.llm.gateway import LLMGateway
from app.main import create_app
from app.matching.requirements import XRequirements
from app.services.matching import XExplanation
from app.workers.tasks import matching as matching_tasks

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"
PERSONAL = {"full_name": "Asha Verma", "email": "asha@example.com", "phone": "9876543210"}


class FakeEmbedder:
    """Bag of words hashed into 384 dimensions: texts sharing words are similar."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = []
        for t in texts:
            vec = [0.0] * 384
            vec[0] = 0.1  # never the zero vector
            for word in re.findall(r"[a-z]+", t.lower()):
                vec[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 383 + 1] += 1.0
            norm = math.sqrt(sum(x * x for x in vec))
            out.append([x / norm for x in vec])
        return out


class FakeProvider:
    """Answers requirement extraction and explanations; records every prompt it is sent."""

    name, model = "fake", "fake-model"

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.error: Exception | None = None
        self.explanation = XExplanation(
            summary="You know the main tools this role asks for.",
            strengths=[{"point": "You have built with Python.", "fact_refs": ["F1"]}],
            gaps=["Docker"],
        )

    async def generate_structured(
        self, *, system: str, user: str, schema: type[BaseModel], **_: Any
    ) -> LLMResult[Any]:
        self.prompts.append(system + "\n" + user)
        if self.error:
            raise self.error
        value: BaseModel
        if schema is XRequirements:
            value = XRequirements(
                required_skills=["Python", "FastAPI", "Haskell"],  # Haskell is not in the JD
                preferred_skills=["Docker"],
                min_years_experience=0,
                max_years_experience=None,
                degree_levels=["bachelor"],
                fields_of_study=[],
                graduation_year_min=None,
                graduation_year_max=None,
                eligibility_notes=[],
                responsibilities=["Build APIs"],
            )
        else:
            value = self.explanation
        return LLMResult(value, "fake", "fake-model", 1, 1)


PY_JD = (
    "We are hiring a backend engineer. Requirements: Python, FastAPI and SQL. "
    "Nice to have: Docker. Freshers welcome. B.Tech in any branch."
)


async def _job(
    db: AsyncSession,
    title: str,
    description: str,
    *,
    location: str = "Bengaluru, India",
    owner: uuid.UUID | None = None,
    company: str = "Acme",
) -> uuid.UUID:
    comp = Company(name=company, normalized_name=f"{company.lower()}-{uuid.uuid4().hex[:8]}")
    db.add(comp)
    await db.flush()
    now = datetime.now(UTC)
    job = Job(
        company_id=comp.id,
        owner_user_id=owner,
        title=title,
        normalized_title=title.lower(),
        location_raw=location,
        locations=[location],
        remote_type="onsite",
        employment_type="full_time",
        description_text=description,
        ats_type="greenhouse",
        first_seen_at=now,
        last_seen_at=now,
        status="open",
        fingerprint=fingerprint(company + str(uuid.uuid4()), title, [location]),
    )
    db.add(job)
    await db.commit()
    return job.id


def _profile(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "personal": PERSONAL,
        "summary": "Backend developer who enjoys building APIs.",
        "education": [{"degree": "B.Tech", "branch": "Computer Science", "graduation_year": 2025}],
        "skills": {"programming_languages": ["Python"], "databases": ["PostgreSQL"]},
        "projects": [
            {
                "name": "Library API",
                "description": "A REST service in Python with FastAPI and SQL storage.",
                "technologies": ["FastAPI"],
            }
        ],
        "preferences": {"locations": ["Bengaluru"]},
    }
    doc.update(overrides)
    return doc


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def gateway_box(provider: FakeProvider) -> dict[str, LLMGateway | None]:
    return {"gateway": None}


@pytest.fixture
def dispatched() -> list[tuple[str, uuid.UUID]]:
    return []


@pytest.fixture
async def api(
    gateway_box: dict[str, LLMGateway | None],
    dispatched: list[tuple[str, uuid.UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_gateway] = lambda: gateway_box["gateway"]
    app.dependency_overrides[get_task_dispatcher] = lambda: lambda t, u: dispatched.append((t, u))
    monkeypatch.setattr(matching_tasks, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(matching_tasks, "build_gateway", lambda: gateway_box["gateway"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _sign_in(c: httpx.AsyncClient, email: str) -> tuple[dict[str, str], uuid.UUID]:
    c.cookies.clear()
    r = await c.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "accept_privacy_notice": True},
    )
    if r.status_code == 409:
        r = await c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code in (200, 201), r.text
    me = await c.get("/api/v1/auth/me")
    return {"X-CSRF-Token": r.json()["csrf_token"]}, uuid.UUID(me.json()["id"])


async def _save_profile(c: httpx.AsyncClient, headers: dict[str, str], doc: dict[str, Any]) -> int:
    current = await c.get("/api/v1/profile")
    revision = current.json()["revision"] if current.status_code == 200 else 0
    r = await c.put(
        "/api/v1/profile",
        json={"expected_revision": revision, "profile": doc},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    rev: int = r.json()["revision"]
    return rev


async def test_without_a_profile(api: httpx.AsyncClient, db: AsyncSession) -> None:
    headers, _ = await _sign_in(api, "a@example.com")
    job_id = await _job(db, "Backend Engineer", PY_JD)
    assert (await api.get(f"/api/v1/jobs/{job_id}/match")).status_code == 409
    assert (await api.post("/api/v1/recommendations/refresh", headers=headers)).status_code == 409
    assert (await api.get("/api/v1/profile/gaps")).status_code == 409
    page = (await api.get("/api/v1/recommendations")).json()
    assert page["items"] == [] and page["refresh"]["status"] == "idle"


async def test_match_without_an_llm(
    api: httpx.AsyncClient, db: AsyncSession, dispatched: list[tuple[str, uuid.UUID]]
) -> None:
    headers, user_id = await _sign_in(api, "a@example.com")
    await _save_profile(api, headers, _profile())
    assert ("matching.embed_profile", user_id) in dispatched
    job_id = await _job(db, "Backend Engineer", PY_JD)

    r = await api.get(f"/api/v1/jobs/{job_id}/match")
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["requirements"]["extractor"] == "taxonomy"
    assert {"Python", "FastAPI", "SQL"} <= set(m["requirements"]["required_skills"])
    assert "Docker" in m["requirements"]["preferred_skills"]
    assert {"Python", "FastAPI", "SQL"} <= set(m["matched_skills"])
    assert m["missing_required"] == []
    assert m["recommendation"] == "strong", m
    assert m["explanation"]["source"] == "rules"
    # Semantic similarity is not assessed without embeddings; it is left out, not scored 0.
    semantic = next(c for c in m["components"] if c["key"] == "semantic")
    assert semantic["score"] is None
    # A strength cites a profile fact that shows the skill.
    assert any(s["facts"] for s in m["explanation"]["strengths"])

    # Cached until something changes.
    again = (await api.get(f"/api/v1/jobs/{job_id}/match")).json()
    assert again["computed_at"] == m["computed_at"]

    # An improved extractor (new version) re-reads the job.
    await db.execute(
        update(JobRequirements)
        .where(JobRequirements.job_id == job_id)
        .values(extractor_version="taxonomy-0", required_skills=[])
    )
    await db.commit()
    reread = (await api.get(f"/api/v1/jobs/{job_id}/match")).json()
    assert reread["computed_at"] != m["computed_at"]
    assert "Python" in reread["requirements"]["required_skills"]
    m = reread

    # A profile change recomputes it.
    await _save_profile(api, headers, _profile(skills={"programming_languages": ["Java"]}))
    changed = (await api.get(f"/api/v1/jobs/{job_id}/match")).json()
    assert changed["computed_at"] != m["computed_at"]
    assert "Python" in changed["matched_skills"]  # still shown by the project description
    assert "Missing" not in str(changed["missing_required"])

    # Other users' private jobs are not visible.
    _, other = await _sign_in(api, "b@example.com")
    private = await _job(db, "Secret Role", PY_JD, owner=other)
    await _sign_in(api, "a@example.com")
    assert (await api.get(f"/api/v1/jobs/{private}/match")).status_code == 404


async def test_requirements_flag_missing_skills_and_gates(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    headers, _ = await _sign_in(api, "a@example.com")
    await _save_profile(api, headers, _profile())
    job_id = await _job(
        db,
        "Senior Platform Engineer",
        "Requirements: Kubernetes, Terraform and Go. 5+ years of experience required.",
    )
    m = (await api.get(f"/api/v1/jobs/{job_id}/match")).json()
    assert {"Kubernetes", "Terraform"} <= set(m["missing_required"])
    assert m["recommendation"] != "strong"
    assert m["eligibility_issues"], m


async def test_llm_requirements_are_grounded_and_explained(
    api: httpx.AsyncClient,
    db: AsyncSession,
    provider: FakeProvider,
    gateway_box: dict[str, LLMGateway | None],
) -> None:
    gateway_box["gateway"] = LLMGateway([provider])
    headers, _ = await _sign_in(api, "a@example.com")
    await _save_profile(api, headers, _profile())
    job_id = await _job(db, "Backend Engineer", PY_JD)

    m = (await api.get(f"/api/v1/jobs/{job_id}/match")).json()
    req = m["requirements"]
    assert req["extractor"] == "llm"
    assert "Haskell" not in req["required_skills"]  # not in the description: dropped
    assert any("Haskell" in d for d in req["dropped"])
    assert m["explanation"]["source"] == "rules"

    explained = (await api.get(f"/api/v1/jobs/{job_id}/match?explain=true")).json()
    ex = explained["explanation"]
    assert ex["source"] == "ai:fake"
    assert ex["strengths"] and ex["strengths"][0]["facts"]
    assert explained["overall"] == m["overall"]  # the AI never changes the score

    # The AI explanation is kept; asking again doesn't call the model.
    calls = len(provider.prompts)
    assert (await api.get(f"/api/v1/jobs/{job_id}/match?explain=true")).json()["explanation"][
        "source"
    ] == "ai:fake"
    assert len(provider.prompts) == calls

    # Nothing personal is ever sent to the model.
    sent = "\n".join(provider.prompts)
    for value in PERSONAL.values():
        assert value not in sent


async def test_an_explanation_with_invented_numbers_is_rejected(
    api: httpx.AsyncClient,
    db: AsyncSession,
    provider: FakeProvider,
    gateway_box: dict[str, LLMGateway | None],
) -> None:
    gateway_box["gateway"] = LLMGateway([provider])
    provider.explanation = XExplanation(
        summary="You beat 97 percent of applicants.", strengths=[], gaps=[]
    )
    headers, _ = await _sign_in(api, "a@example.com")
    await _save_profile(api, headers, _profile())
    job_id = await _job(db, "Backend Engineer", PY_JD)
    m = (await api.get(f"/api/v1/jobs/{job_id}/match?explain=true")).json()
    assert m["explanation"]["source"] == "rules"


async def test_recommendations_refresh(
    api: httpx.AsyncClient, db: AsyncSession, dispatched: list[tuple[str, uuid.UUID]]
) -> None:
    headers, user_id = await _sign_in(api, "a@example.com")
    await _save_profile(api, headers, _profile())
    good = await _job(db, "Python Backend Engineer", PY_JD)
    weak = await _job(
        db, "Platform Engineer", "Requirements: Kubernetes, Terraform, Go. Python is a plus."
    )
    elsewhere = await _job(db, "Python Developer", PY_JD, location="Berlin, Germany")
    _, other = await _sign_in(api, "b@example.com")
    hidden = await _job(db, "Private Python Role", PY_JD, owner=other)
    headers, _ = await _sign_in(api, "a@example.com")

    r = await api.post("/api/v1/recommendations/refresh", headers=headers)
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert ("matching.refresh", user_id) in dispatched
    # A second request while one is queued doesn't queue another.
    await api.post("/api/v1/recommendations/refresh", headers=headers)
    assert dispatched.count(("matching.refresh", user_id)) == 1

    await matching_tasks._refresh(user_id)  # what the worker runs

    page = (await api.get("/api/v1/recommendations?include_poor=true")).json()
    assert page["refresh"]["status"] == "done", page["refresh"]
    ids = [i["job"]["id"] for i in page["items"]]
    assert ids[0] == str(good)
    assert str(weak) in ids
    assert str(elsewhere) not in ids  # outside the preferred locations
    assert str(hidden) not in ids  # another user's private job
    scores = [i["overall"] for i in page["items"]]
    assert scores == sorted(scores, reverse=True)
    assert page["needs_refresh"] is False

    default = (await api.get("/api/v1/recommendations")).json()
    assert all(i["recommendation"] != "poor" for i in default["items"])

    gaps = (await api.get("/api/v1/profile/gaps")).json()
    assert gaps["based_on"] == len(ids)
    assert "Kubernetes" in [g["skill"] for g in gaps["missing"]]
    assert "Python" in [g["skill"] for g in gaps["in_demand_you_have"]]

    # Editing the profile makes the stored results stale until the next refresh.
    await _save_profile(api, headers, _profile(summary="Now also learning Kubernetes."))
    stale = (await api.get("/api/v1/recommendations?include_poor=true")).json()
    assert stale["items"] == [] and stale["needs_refresh"] is True


async def test_refresh_with_no_matching_jobs_says_why(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    headers, user_id = await _sign_in(api, "a@example.com")
    await _save_profile(api, headers, _profile())
    await _job(db, "Python Developer", PY_JD, location="Berlin, Germany")
    await matching_tasks._refresh(user_id)
    status = (await api.get("/api/v1/recommendations")).json()["refresh"]
    assert status["status"] == "done" and "preferences" in status["message"]


async def test_refresh_stops_calling_a_failing_llm(
    api: httpx.AsyncClient,
    db: AsyncSession,
    provider: FakeProvider,
    gateway_box: dict[str, LLMGateway | None],
) -> None:
    provider.error = LLMTransientError("rate limited")
    gateway_box["gateway"] = LLMGateway([provider])
    headers, user_id = await _sign_in(api, "a@example.com")
    await _save_profile(api, headers, _profile())
    for n in range(3):
        await _job(db, f"Python Backend Engineer {n}", PY_JD)
    await matching_tasks._refresh(user_id)
    page = (await api.get("/api/v1/recommendations?include_poor=true")).json()
    assert page["refresh"]["status"] == "done" and page["total"] == 3
    assert len(provider.prompts) == 1  # one failure, then the rules for the rest
