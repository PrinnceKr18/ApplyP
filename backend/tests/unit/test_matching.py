from datetime import date
from typing import Any

import pytest
from pydantic import BaseModel

from app.llm.base import LLMResult, LLMUnavailableError
from app.llm.gateway import LLMGateway
from app.matching.requirements import (
    Requirements,
    XRequirements,
    extract,
    from_llm_output,
    taxonomy_extract,
)
from app.matching.scoring import (
    Candidate,
    JobFacts,
    degree_level,
    get_config,
    months_between,
    parse_month,
    role_match,
    score,
)
from app.matching.taxonomy import build, get_taxonomy
from app.services.matching import XExplanation, ai_explanation, rules_explanation

TAX = get_taxonomy()
CFG = get_config()

JD = """Machine Learning Engineer (Freshers welcome)
We are hiring 2025/2026 batch graduates. B.Tech in Computer Science or related field.
Requirements:
- Strong Python and SQL
- Experience with PyTorch or TensorFlow
- Built REST APIs with FastAPI
Nice to have:
- Docker, Kubernetes
- Exposure to LangChain
Send your CV to careers@example.com. The rest of the team works from Bengaluru."""


# ---------- taxonomy ----------


def test_taxonomy_finds_skills_without_false_positives() -> None:
    found = TAX.find(JD)
    assert {"Python", "SQL", "PyTorch", "TensorFlow", "FastAPI", "Docker", "Kubernetes"} <= found
    assert "Computer Vision" not in found  # "CV" means résumé here
    assert "REST APIs" in found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Python.", {"Python"}),
        ("React Native apps", {"React Native"}),
        ("C++ and C#", {"C++", "C#"}),
        ("scikit-learn, sklearn", {"scikit-learn"}),
        ("LangChain/LlamaIndex", {"LangChain", "LlamaIndex"}),
        ("pythonic code", set()),
        ("we go to the office", set()),
        ("Golang services", {"Go"}),
    ],
)
def test_taxonomy_boundaries(text: str, expected: set[str]) -> None:
    assert TAX.find(text) == expected


def test_taxonomy_normalizes_aliases_and_rejects_conflicts() -> None:
    assert TAX.normalize("k8s") == "Kubernetes"
    assert TAX.normalize("Go") == "Go" and TAX.normalize("r") == "R"  # entered as a skill
    assert TAX.normalize("Unknown Thing") is None
    with pytest.raises(ValueError, match="maps to both"):
        build({"categories": {"x": {"A": ["same"], "B": ["same"]}}})


# ---------- requirement extraction ----------


def test_taxonomy_extractor_splits_required_and_preferred() -> None:
    r = taxonomy_extract(JD, TAX)
    assert {"Python", "SQL", "PyTorch", "FastAPI"} <= set(r.required_skills)
    assert {"Docker", "Kubernetes", "LangChain"} <= set(r.preferred_skills)
    assert r.min_years == 0
    assert r.degree_levels == ["bachelor"]  # not "master" from the "me" in "welcome"
    assert (r.graduation_year_min, r.graduation_year_max) == (2025, 2026)


@pytest.mark.parametrize(
    ("text", "levels"),
    [
        ("You will be working with us", []),
        ("BE/B.Tech in CSE", ["bachelor"]),
        ("M.Tech or MCA preferred", ["master"]),
        ("PhD in ML", ["phd"]),
        ("Any graduate can apply", ["bachelor"]),
        ("Post-graduate in management", ["master"]),
        ("Students graduating in 2026", []),
    ],
)
def test_degree_levels_in_descriptions(text: str, levels: list[str]) -> None:
    assert taxonomy_extract(text, TAX).degree_levels == levels


def _x(**kw: Any) -> XRequirements:
    base: dict[str, Any] = {
        "required_skills": [],
        "preferred_skills": [],
        "min_years_experience": None,
        "max_years_experience": None,
        "degree_levels": [],
        "fields_of_study": [],
        "graduation_year_min": None,
        "graduation_year_max": None,
        "eligibility_notes": [],
        "responsibilities": [],
    }
    return XRequirements(**{**base, **kw})


def test_llm_output_is_grounded_in_the_description() -> None:
    x = _x(
        required_skills=["Python", "sql", "Golang", "5 years of Rust"],
        preferred_skills=["Docker", "Python"],
        min_years_experience=3,
        degree_levels=["bachelor", "phd"],
        graduation_year_min=2025,
        graduation_year_max=2027,
        fields_of_study=["Computer Science", "Mechanical Engineering"],
    )
    r = from_llm_output(x, JD, TAX)
    assert r.required_skills == ["Python", "SQL"]  # canonicalized; invented ones dropped
    assert r.preferred_skills == ["Docker"]  # not repeated from required
    assert r.min_years is None  # "3" isn't in the text
    assert r.degree_levels == ["bachelor"]
    assert (r.graduation_year_min, r.graduation_year_max) == (2025, None)
    assert r.fields_of_study == ["Computer Science"]
    assert any("Golang" in d for d in r.dropped) and any("phd" in d for d in r.dropped)


class FakeGateway:
    def __init__(self, value: BaseModel | None = None, error: Exception | None = None) -> None:
        self.value, self.error, self.calls = value, error, 0

    async def generate_structured(self, *, schema: type[BaseModel], **_: Any) -> LLMResult[Any]:
        self.calls += 1
        if self.error:
            raise self.error
        assert isinstance(self.value, schema)
        return LLMResult(self.value, "fake", "fake-1", 1, 1)


async def test_extract_falls_back_to_taxonomy_when_no_llm_answers() -> None:
    gw = FakeGateway(error=LLMUnavailableError("down"))
    r = await extract(gw, "ML Engineer", "Acme", JD, TAX)  # type: ignore[arg-type]
    assert r.extractor == "taxonomy" and gw.calls == 1
    ok = await extract(FakeGateway(_x(required_skills=["Python"])), "t", "c", JD, TAX)  # type: ignore[arg-type]
    assert ok.extractor == "llm" and ok.required_skills == ["Python"]


# ---------- dates and degrees ----------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("May 2025", (2025, 5)),
        ("Sept 2024", (2024, 9)),
        ("Jan '24", (2024, 1)),
        ("2025-07", (2025, 7)),
        ("07/2025", (2025, 7)),
        ("2023", (2023, 6)),
        ("Present", (2026, 12)),
        ("someday", None),
    ],
)
def test_parse_month(value: str, expected: tuple[int, int] | None) -> None:
    assert parse_month(value, today=date(2026, 12, 6)) == expected


def test_months_between_is_inclusive() -> None:
    assert months_between("May 2025", "July 2025") == 3
    assert months_between("Jan 2026", "", today=date(2026, 12, 6)) == 12
    assert months_between("nonsense", "2025") == 0


@pytest.mark.parametrize(
    ("degree", "level"),
    [("B.Tech", "bachelor"), ("BE", "bachelor"), ("M.Sc Data Science", "master"),
     ("MCA", "master"), ("Ph.D.", "phd"), ("Diploma in CS", "diploma"), ("Class XII", None)],
)  # fmt: skip
def test_degree_level(degree: str, level: str | None) -> None:
    assert degree_level(degree) == level


# ---------- scoring ----------


def _cand(**kw: Any) -> Candidate:
    base: dict[str, Any] = {
        "skills": {"Python", "SQL", "PyTorch", "FastAPI", "Git"},
        "experience_months": 0,
        "internship_months": 3,
        "degree_levels": ["bachelor"],
        "fields_of_study": ["Computer Science"],
        "graduation_years": [2026],
        "preferred_locations": ["Bengaluru"],
        "work_modes": ["onsite", "hybrid", "remote"],
        "employment_types": ["full_time"],
        "fact_similarities": [("f1", 0.78), ("f2", 0.74), ("f3", 0.70), ("f4", 0.40)],
    }
    return Candidate(**{**base, **kw})


def _req(**kw: Any) -> Requirements:
    base: dict[str, Any] = {
        "extractor": "llm",
        "extractor_version": "llm-1",
        "required_skills": ["Python", "SQL", "PyTorch", "FastAPI"],
        "preferred_skills": ["Docker", "Kubernetes"],
        "min_years": 0,
        "degree_levels": ["bachelor"],
        "graduation_year_min": 2025,
        "graduation_year_max": 2026,
    }
    return Requirements(**{**base, **kw})


JOB = JobFacts("ML Engineer", "Bangalore, India", ["Bangalore, India"], "onsite", "full_time")


def test_a_good_fit_is_a_strong_match() -> None:
    m = score(_req(), JOB, _cand(), CFG)
    comps = {c.key: c for c in m.components}
    assert comps["required_skills"].score == 100
    assert comps["preferred_skills"].score == 0
    assert comps["location"].score == 100  # Bangalore == Bengaluru
    assert m.recommendation == "strong" and m.overall >= 70
    assert m.missing_preferred == ["Docker", "Kubernetes"] and m.eligibility_issues == []


def test_scores_are_deterministic() -> None:
    assert score(_req(), JOB, _cand(), CFG) == score(_req(), JOB, _cand(), CFG)


def test_missing_skills_and_experience_lower_the_score() -> None:
    m = score(_req(min_years=4), JOB, _cand(skills={"Python"}), CFG)
    assert m.missing_required == ["SQL", "PyTorch", "FastAPI"]
    assert "Asks for 4+ years of experience." in m.eligibility_issues
    assert m.recommendation in ("possible", "poor")


def test_graduation_year_outside_range_makes_it_unlikely() -> None:
    m = score(_req(), JOB, _cand(graduation_years=[2023]), CFG)
    assert m.recommendation == "poor"
    assert any("graduation years 2025–2026" in i for i in m.eligibility_issues)


def test_location_and_job_type_mismatches_cap_at_possible() -> None:
    pune = JobFacts("ML Engineer", "Pune", ["Pune"], "onsite", "internship")
    m = score(_req(), pune, _cand(), CFG)
    assert m.recommendation == "possible"
    assert "Not in your preferred locations." in m.eligibility_issues
    assert any("internship role" in i for i in m.eligibility_issues)

    remote = JobFacts("ML Engineer", "Remote", ["Remote"], "remote", "full_time")
    assert {c.key: c for c in score(_req(), remote, _cand(), CFG).components}[
        "location"
    ].score == 100


def test_unassessed_components_are_left_out_not_zeroed() -> None:
    m = score(
        _req(required_skills=[], preferred_skills=[]),
        JobFacts("Role", "", [], "unknown", "unknown"),
        _cand(fact_similarities=[]),
        CFG,
    )
    assessed = [c.key for c in m.components if c.score is not None]
    assert assessed == ["experience", "education"]
    # No evidence about fit: a below-threshold neutral value, and said so.
    assert m.overall == 40 and m.recommendation == "poor"
    assert any("no skills to compare" in i for i in m.eligibility_issues)


def test_no_restrictions_is_not_evidence_of_fit() -> None:
    # A non-technical job (no skills listed, low relevance) open to everyone.
    m = score(
        _req(required_skills=[], preferred_skills=[], min_years=None, degree_levels=[]),
        JOB,
        _cand(fact_similarities=[("f1", 0.62), ("f2", 0.60)]),
        CFG,
    )
    assert m.recommendation == "poor" and m.overall < 45

    # Falling short on eligibility scales a good fit down.
    good = score(_req(), JOB, _cand(), CFG).overall
    short = score(_req(min_years=2), JOB, _cand(), CFG).overall
    assert short < good


def test_internships_count_half_toward_experience() -> None:
    m = score(_req(min_years=1), JOB, _cand(internship_months=12), CFG)
    exp = {c.key: c for c in m.components}["experience"]
    assert exp.score == 80.0 and "internships count half" in exp.detail


# ---------- explanations ----------


def test_rules_explanation_uses_only_computed_facts() -> None:
    m = score(_req(), JOB, _cand(skills={"Python", "SQL"}), CFG)
    ev = [{"type": "skill", "skill": "Python", "fact_ids": ["f1"]}]
    e = rules_explanation(m, ev, {"f1": "Built a RAG chatbot in Python"})
    assert e.source == "rules" and str(m.overall) in e.summary
    assert e.strengths[0].facts[0].text == "Built a RAG chatbot in Python"
    assert "Missing required skill: PyTorch" in e.gaps


async def test_ai_explanation_is_rejected_if_it_invents_numbers_or_cites_nothing() -> None:
    m = score(_req(), JOB, _cand(), CFG)
    ev = [{"type": "skill", "skill": "Python", "fact_ids": ["f1"]}]
    facts = {"f1": "Built a RAG chatbot in Python"}

    invented = XExplanation(summary="You beat 95% of applicants.", strengths=[], gaps=[])
    gw: Any = FakeGateway(invented)
    assert await ai_explanation(gw, "ML", "Acme", m, ev, facts) is None

    good = XExplanation(
        summary="A strong fit for your Python background.",
        strengths=[
            {"point": "You have built with Python.", "fact_refs": ["F1"]},  # type: ignore[list-item]
            {"point": "You are a great leader.", "fact_refs": []},  # type: ignore[list-item]
        ],
        gaps=["Docker is a nice-to-have you could add."],
    )
    out = await ai_explanation(FakeGateway(good), "ML", "Acme", m, ev, facts)  # type: ignore[arg-type]
    assert out is not None and out.source == "ai:fake"
    assert [s.point for s in out.strengths] == ["You have built with Python."]  # uncited dropped


def test_gateway_type_is_compatible() -> None:
    # The fake mirrors LLMGateway's method used by the code under test.
    assert hasattr(LLMGateway, "generate_structured")


def test_taxonomy_extractor_judges_each_sentence() -> None:
    r = taxonomy_extract(
        "Requirements: Python, FastAPI and SQL. Nice to have: Docker. Kubernetes is a plus.", TAX
    )
    assert r.required_skills == ["FastAPI", "Python", "SQL"]
    assert r.preferred_skills == ["Docker", "Kubernetes"]


def test_none_of_the_required_skills_is_unlikely() -> None:
    m = score(_req(required_skills=["Salesforce", "Negotiation"]), JOB, _cand(), CFG)
    assert m.recommendation == "poor"
    assert "Your profile shows none of the skills this job requires." in m.eligibility_issues


@pytest.mark.parametrize(
    ("location", "open_to_india"),
    [
        ("Remote", True),
        ("Remote - APAC", True),
        ("Remote, India", True),
        ("Anywhere", True),
        ("Remote, United States", False),
        ("Remote, Poland; Remote, United Kingdom", False),
    ],
)
def test_remote_jobs_limited_to_other_countries(location: str, open_to_india: bool) -> None:
    job = JobFacts("ML Engineer", location, location.split("; "), "remote", "full_time")
    m = score(_req(), job, _cand(preferred_locations=["India"]), CFG)
    loc = {c.key: c for c in m.components}["location"]
    assert (loc.score == 100) is open_to_india
    assert (m.recommendation == "strong") is open_to_india


def test_soft_skills_and_company_names_are_not_hard_skills() -> None:
    assert TAX.is_soft_skill("Communication") and TAX.is_soft_skill("strong communication skills")
    assert not TAX.is_soft_skill("Python") and not TAX.is_soft_skill("Python and teamwork")
    assert "Git" not in TAX.find("Join GitLab, the DevSecOps platform. We use GitHub too.")
    assert TAX.find("Experience with Git and version control") == {"Git"}


@pytest.mark.parametrize(
    ("title", "ratio"),
    [
        ("Software Development Engineer Intern", 1.0),
        ("Senior Backend Developer", 0.5),
        ("ML Engineer II", 1.0),
        ("Recruiter, R&D (APJ)", 0.0),
    ],
)
def test_role_match_ignores_seniority_and_synonyms(title: str, ratio: float) -> None:
    match = role_match(title, ["Software Engineer", "Machine Learning Engineer"])
    assert match is not None and match[1] == ratio
    assert role_match(title, []) is None


def test_a_matching_title_carries_a_job_that_lists_no_skills() -> None:
    no_skills = _req(required_skills=[], preferred_skills=[], degree_levels=[], min_years=None)
    weak = [("f1", 0.62)]
    intern = JobFacts("Software Development Engineer Intern", "Bangalore", ["Bangalore"],
                      "onsite", "internship")  # fmt: skip
    recruiter = JobFacts("Recruiter", "Bangalore", ["Bangalore"], "onsite", "full_time")
    cand = _cand(target_roles=["Software Engineer"], fact_similarities=weak,
                 employment_types=["full_time", "internship"])  # fmt: skip
    assert score(no_skills, intern, cand, CFG).recommendation == "possible"
    assert score(no_skills, recruiter, cand, CFG).recommendation == "poor"
