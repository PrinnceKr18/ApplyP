import uuid

from app.schemas.profile import CandidateProfile
from app.services.profile_facts import assign_item_ids, derive_facts, split_lines

USER = uuid.UUID("00000000-0000-0000-0000-000000000001")
BULLETS = "- Built a RAG pipeline\n\n* Cut latency by 30%\n1. Wrote tests"


def _profile() -> CandidateProfile:
    return assign_item_ids(
        CandidateProfile.model_validate(
            {
                "summary": "Final-year CSE student focused on GenAI.",
                "education": [
                    {
                        "degree": "B.Tech",
                        "branch": "CSE",
                        "institution": "Example Institute",
                        "graduation_year": 2026,
                        "cgpa": 8.4,
                    }
                ],
                "experience": [
                    {
                        "role": "ML Intern",
                        "organization": "Acme",
                        "description": BULLETS,
                    }
                ],
                "projects": [
                    {
                        "name": "PDF Assistant",
                        "description": "Chat with PDFs.",
                        "technologies": ["Python", "LangChain"],
                        "outcomes": ["Answers in under 2s"],
                    }
                ],
                "skills": {"programming_languages": ["Python", "C++"]},
                "certifications": [{"name": "Deep Learning", "issuer": "Coursera"}],
                "achievements": [{"description": "Won a hackathon", "year": 2025}],
            }
        )
    )


def test_split_lines_strips_bullets_and_blank_lines() -> None:
    assert split_lines("- a\n\n*  b \n1) c\n• d") == ["a", "b", "c", "d"]


def test_every_section_becomes_facts_with_context() -> None:
    facts = derive_facts(USER, _profile())
    by_kind: dict[str, list[str]] = {}
    for f in facts:
        by_kind.setdefault(f.kind, []).append(f.text)

    assert by_kind["experience_bullet"] == [
        "Built a RAG pipeline",
        "Cut latency by 30%",
        "Wrote tests",
    ]
    assert by_kind["education"] == ["B.Tech in CSE at Example Institute (2026) with CGPA 8.4/10"]
    assert by_kind["skill"] == ["Python", "C++"]
    assert by_kind["project_outcome"] == ["Answers in under 2s"]
    assert by_kind["certification"] == ["Deep Learning — Coursera"]
    bullet = next(f for f in facts if f.kind == "experience_bullet")
    assert bullet.structured["organization"] == "Acme"


def test_ids_are_stable_for_unchanged_text_and_change_for_edits() -> None:
    profile = _profile()
    before = {f.text: f.id for f in derive_facts(USER, profile)}

    profile.experience[0].description = BULLETS.replace("30%", "40%")
    after = {f.text: f.id for f in derive_facts(USER, profile)}

    assert after["Built a RAG pipeline"] == before["Built a RAG pipeline"]
    assert after["Wrote tests"] == before["Wrote tests"]
    assert "Cut latency by 40%" in after and "Cut latency by 30%" not in after


def test_ids_differ_between_users() -> None:
    profile = _profile()
    other = uuid.UUID("00000000-0000-0000-0000-000000000002")
    assert {f.id for f in derive_facts(USER, profile)}.isdisjoint(
        {f.id for f in derive_facts(other, profile)}
    )


def test_duplicate_lines_collapse() -> None:
    profile = _profile()
    profile.experience[0].description = "Wrote tests\nwrote   TESTS"
    bullets = [f for f in derive_facts(USER, profile) if f.kind == "experience_bullet"]
    assert len(bullets) == 1


def test_personal_details_never_become_facts() -> None:
    profile = _profile()
    profile.personal.email = "someone@example.com"
    profile.personal.phone = "+91 98765 43210"
    texts = " ".join(f.text for f in derive_facts(USER, profile))
    assert "example.com" not in texts and "98765" not in texts
