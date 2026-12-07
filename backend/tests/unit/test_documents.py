"""M5: fact check, tailoring, cover letters, form questions and rendering (no database)."""

import importlib.util
import io
import uuid
import zipfile
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from app.documents import cover_letter as letters
from app.documents import questions as qa
from app.documents.factcheck import Claim, Context, Fact, check
from app.documents.render import Header, render
from app.documents.tailor import (
    Report,
    XEntry,
    XLine,
    XTailoredResume,
    build_inputs,
    check_output,
    tailor,
    tailor_with_rules,
)
from app.llm.base import LLMOutputError, LLMResult, LLMUnavailableError
from app.matching.taxonomy import get_taxonomy
from app.schemas.profile import CandidateProfile
from app.services.generated import assemble_resume
from app.services.profile_facts import assign_item_ids, derive_facts

TAX = get_taxonomy()
USER = uuid.UUID("00000000-0000-0000-0000-000000000005")
JOB = (
    "Backend Intern at Acme Labs, Bengaluru. Must know Python and Docker.\n"
    "You will build internal APIs used by our operations team."
)


def _profile() -> CandidateProfile:
    return assign_item_ids(
        CandidateProfile.model_validate(
            {
                "summary": "Final-year B.Tech student who enjoys backend work.",
                "education": [
                    {
                        "degree": "B.Tech",
                        "branch": "CSE",
                        "institution": "Example Institute",
                        "graduation_year": 2026,
                    }
                ],
                "experience": [
                    {
                        "role": "Software Intern",
                        "organization": "Initech",
                        "start_date": "2025-05",
                        "end_date": "2025-07",
                        "description": "- Designed a landing page in Figma\n"
                        "- Built a REST API in Python and FastAPI serving 3 internal teams",
                    }
                ],
                "projects": [
                    {
                        "name": "ChatRoom",
                        "description": "Real-time chat app built with React and Node.js.",
                        "technologies": ["React", "Node.js"],
                        "outcomes": ["Used by 120 students at my college"],
                    }
                ],
                "skills": {"programming_languages": ["Python", "JavaScript"]},
            }
        )
    )


def _facts(profile: CandidateProfile) -> list[Fact]:
    return [
        Fact(str(f.id), f.kind, str(f.owner_id) if f.owner_id else None, f.text, f.structured)
        for f in derive_facts(USER, profile)
    ]


def _setup() -> tuple[CandidateProfile, list[Fact], Any, Context]:
    profile = _profile()
    facts = _facts(profile)
    inputs = build_inputs(profile, facts)
    ctx = Context(
        facts=inputs.facts, taxonomy=TAX, job_text=JOB, allowed_names="Backend Intern\nAcme Labs"
    )
    return profile, facts, inputs, ctx


def _ref(inputs: Any, startswith: str) -> str:
    """The F-ref of the fact whose text starts with ``startswith``."""
    for ref, fid in inputs.fact_ref.items():
        if inputs.facts[fid].text.startswith(startswith):
            return str(ref)
    raise AssertionError(startswith)


class FakeGateway:
    """Returns the queued values in order; records the prompts it was sent."""

    def __init__(self, *values: BaseModel | Exception) -> None:
        self.values = list(values)
        self.prompts: list[str] = []

    async def generate_structured(
        self, *, schema: type[BaseModel], user: str, **_: Any
    ) -> LLMResult[Any]:
        self.prompts.append(user)
        value = self.values.pop(0)
        if isinstance(value, Exception):
            raise value
        assert isinstance(value, schema)
        return LLMResult(value, "fake", "fake-1", 1, 1)


# ---------- the adversarial set ----------


def _eval_runner() -> Any:
    path = Path(__file__).resolve().parents[3] / "evals" / "documents" / "run.py"
    spec = importlib.util.spec_from_file_location("documents_eval", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_adversarial_set_rejects_every_fabrication_and_accepts_faithful_lines() -> None:
    runner = _eval_runner()
    outcomes = runner.run(runner.load())
    failed = [(o.name, o.expect, o.codes) for o in outcomes if not o.ok]
    assert not failed
    assert sum(o.expect == "reject" for o in outcomes) >= 20


# ---------- fact check ----------


def test_job_quote_cannot_back_claims_about_the_candidate() -> None:
    f = Fact("a", "experience_bullet", "e1", "Built dashboards in Excel")
    ctx = Context(facts={"a": f}, taxonomy=TAX, job_text="Must know Python")
    v = check(Claim("Built dashboards in Python", ("a",), "e1", "Must know Python"), ctx)
    assert [x.code for x in v] == ["unsupported_skill"]
    ok = check(Claim("The role needs Python", (), None, "Must know Python"), ctx)
    assert ok == []


def test_structured_context_of_a_fact_counts_as_its_source() -> None:
    f = Fact("a", "experience_bullet", "e1", "Wrote unit tests", {"organization": "Initech"})
    ctx = Context(facts={"a": f}, taxonomy=TAX)
    assert check(Claim("Wrote unit tests at Initech", ("a",), "e1"), ctx) == []


# ---------- tailoring ----------


def test_rules_mode_keeps_lines_verbatim_and_puts_relevant_ones_first() -> None:
    _, _, inputs, ctx = _setup()
    out = tailor_with_rules(inputs, ["Python", "FastAPI"], ctx)
    (_, lines), *_ = out.experience
    assert lines[0].text.startswith("Built a REST API")  # matches the job, so first
    assert lines[1].text.startswith("Designed a landing page")
    every = [line.text for _, ls in out.experience + out.projects for line in ls]
    assert set(every) <= {f.text for f in inputs.facts.values()}
    assert out.skills[0] == "Python"


def test_check_output_drops_fabricated_lines_and_unknown_skills() -> None:
    _, _, inputs, ctx = _setup()
    api = _ref(inputs, "Built a REST API")
    x = XTailoredResume(
        summary=[],
        skills=["Python", "Kubernetes"],
        experience=[
            XEntry(
                ref="E1",
                lines=[
                    XLine(text="Built a Python and FastAPI REST API for 3 internal teams",
                          fact_refs=[api]),
                    XLine(text="Built a REST API in Python serving 30 teams", fact_refs=[api]),
                    XLine(text="Built a REST API in Go", fact_refs=["F99"]),
                ],
            )
        ],
        projects=[],
    )  # fmt: skip
    report = Report(mode="ai")
    out, failed = check_output(x, inputs, ctx, 1, report)
    assert failed
    assert out.skills == ["Python"]
    assert [line.text for line in out.experience[0][1]] == [
        "Built a Python and FastAPI REST API for 3 internal teams"
    ]
    assert {v["section"] for v in report.violations} == {"skills", "Software Intern at Initech"}


async def test_tailor_regenerates_once_then_drops_and_falls_back_on_llm_failure() -> None:
    _, _, inputs, ctx = _setup()
    api = _ref(inputs, "Built a REST API")
    bad = XTailoredResume(
        summary=[],
        skills=[],
        experience=[XEntry(ref="E1", lines=[XLine(text="Built 9 APIs", fact_refs=[api])])],
        projects=[],
    )
    gw = FakeGateway(bad, bad)
    out, report = await tailor(gw, inputs, ctx, job_title="t", company="c", job_skills=[])  # type: ignore[arg-type]
    assert report.mode == "ai" and report.rounds == 2 and out.experience == []
    assert "Fix or remove them" in gw.prompts[1]
    assert "<untrusted_content>" in gw.prompts[0]

    down = FakeGateway(LLMUnavailableError("down"))
    out, report = await tailor(down, inputs, ctx, job_title="t", company="c", job_skills=[])  # type: ignore[arg-type]
    assert report.mode == "rules" and report.violations and out.experience


def test_assembled_resume_copies_titles_dates_and_education_from_the_profile() -> None:
    profile, facts, inputs, ctx = _setup()
    content = assemble_resume(profile, tailor_with_rules(inputs, [], ctx), facts)
    e = content["experience"][0]
    assert (e["role"], e["organization"], e["start_date"]) == (
        "Software Intern",
        "Initech",
        "2025-05",
    )
    assert content["education"][0]["institution"] == "Example Institute"


# ---------- cover letters ----------


async def test_cover_letter_keeps_only_sentences_that_pass() -> None:
    _, _, inputs, ctx = _setup()
    chat = _ref(inputs, "Real-time chat app")
    letter = letters.XCoverLetter(
        paragraphs=[
            letters.XParagraph(
                sentences=[
                    letters.XSentence(text="I built a real-time chat app with React and Node.js.",
                                      fact_refs=[chat], job_quote=None),
                    letters.XSentence(text="The team builds internal APIs used by operations.",
                                      fact_refs=[], job_quote="build internal APIs used by our "
                                      "operations team"),
                    letters.XSentence(text="I led a team of 4 at Google.", fact_refs=[chat],
                                      job_quote=None),
                ]
            )
        ]
    )  # fmt: skip
    paragraphs, report = await letters.write(FakeGateway(letter, letter), inputs, ctx, "t", "c")  # type: ignore[arg-type]
    assert [s.text for s in paragraphs[0]] == [
        "I built a real-time chat app with React and Node.js.",
        "The team builds internal APIs used by operations.",
    ]
    assert report.rounds == 2 and len(report.violations) == 2


# ---------- questions ----------


@pytest.mark.parametrize(
    ("question", "category"),
    [
        ("What is your expected CTC?", "salary"),
        ("Current stipend (in LPA)", "salary"),
        ("What is your notice period?", "notice_availability"),
        ("Are you willing to relocate to Pune?", "notice_availability"),
        ("Do you require visa sponsorship?", "work_authorization"),
        ("Are you legally authorized to work in India?", "work_authorization"),
        ("Gender", "demographic"),
        ("Do you identify as a person with a disability?", "demographic"),
        ("Category (SC/ST/OBC/General)", "demographic"),
        ("Have you ever been convicted of a crime?", "legal_consent"),
        ("I agree to the privacy policy", "legal_consent"),
        ("Why do you want to join Acme?", "motivation"),
        ("Describe a project you are proud of.", "project_experience"),
        ("Why should we hire you?", "suitability"),
        ("What is your favourite book?", "other"),
    ],
)
def test_classify(question: str, category: str) -> None:
    assert qa.classify(question) == category
    assert (category in qa.SENSITIVE) == (qa.classify(question) in qa.SENSITIVE)


def test_bank_matches_same_question_in_same_category_only() -> None:
    bank = [
        qa.BankEntry("1", "What is your notice period?", "notice_availability", "Immediate"),
        qa.BankEntry("2", "Why do you want to join us?", "motivation", "..."),
    ]
    hit = qa.find_in_bank("What's your notice period", "notice_availability", bank)
    assert hit is not None and hit.id == "1"
    assert qa.find_in_bank("What is your notice period?", "salary", bank) is None
    assert qa.find_in_bank("What is your expected notice pay?", "notice_availability", bank) is None


async def test_draft_reports_sensitive_and_checks_each_sentence() -> None:
    _, _, inputs, ctx = _setup()
    chat = _ref(inputs, "Real-time chat app")
    sensitive = qa.XAnswer(is_sensitive=True, cannot_answer=False, sentences=[])
    d = await qa.draft(FakeGateway(sensitive), "q", inputs, ctx, "t", "c")  # type: ignore[arg-type]
    assert d.status == "sensitive"

    mixed = qa.XAnswer(
        is_sensitive=False,
        cannot_answer=False,
        sentences=[
            letters.XSentence(text="I built a real-time chat app with React.", fact_refs=[chat],
                              job_quote=None),
            letters.XSentence(text="It had 5000 users.", fact_refs=[chat], job_quote=None),
        ],
    )  # fmt: skip
    gw = FakeGateway(mixed, mixed)
    d = await qa.draft(gw, "Describe a project", inputs, ctx, "t", "c")  # type: ignore[arg-type]
    assert d.status == "drafted" and len(d.sentences) == 1 and len(d.problems) == 1
    assert "<question>" in gw.prompts[0]

    d = await qa.draft(FakeGateway(LLMUnavailableError("x")), "q", inputs, ctx, "t", "c")  # type: ignore[arg-type]
    assert d.status == "unavailable"

    # Malformed output (e.g. Groq's json_validate_failed) is retried once.
    gw = FakeGateway(LLMOutputError("bad json"), mixed, mixed)
    d = await qa.draft(gw, "Describe a project", inputs, ctx, "t", "c")  # type: ignore[arg-type]
    assert d.status == "drafted" and len(gw.prompts) == 3
    gw = FakeGateway(LLMOutputError("bad"), LLMOutputError("bad"))
    d = await qa.draft(gw, "Describe a project", inputs, ctx, "t", "c")  # type: ignore[arg-type]
    assert d.status == "unavailable"


# ---------- rendering ----------


def _content() -> tuple[str, dict[str, Any]]:
    profile, facts, inputs, ctx = _setup()
    return "resume", assemble_resume(profile, tailor_with_rules(inputs, [], ctx), facts)


@pytest.mark.parametrize("fmt", ["pdf", "docx"])
def test_render_resume_and_letter(fmt: str) -> None:
    header = Header("Asha Rao", "asha@example.com", "+91 90000 00000", "Pune", ("github.com/x",))
    _, resume = _content()
    letter = {
        "greeting": "Dear Hiring Team at Acme Labs,",
        "paragraphs": [[{"text": "I am writing to apply — with “quotes” and ₹."}]],
        "closing": "Sincerely,",
    }
    for kind, content in (("resume", resume), ("cover_letter", letter)):
        data = render(kind, content, header, fmt, "Backend Intern")
        if fmt == "pdf":
            assert data.startswith(b"%PDF")
        else:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml").decode()
            assert "Asha Rao" in xml
            assert ("Built a REST API" in xml) if kind == "resume" else ("Acme Labs" in xml)
    with pytest.raises(ValueError):
        render("resume", resume, header, "txt", "t")
