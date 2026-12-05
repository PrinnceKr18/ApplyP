"""Deterministic derivation of atomic, citable facts from a candidate profile.

No LLM is involved: every fact is text the candidate wrote (or confirmed), split into the
smallest unit a resume line or answer could cite. Fact ids are uuid5 of
(user, owner item, kind, normalized text), so a fact whose text is unchanged keeps its id
across saves and existing citations stay valid; edited text yields a new fact.
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.schemas.profile import CandidateProfile, FactKind

_NAMESPACE = uuid.UUID("6f1d2c3a-5b7e-4c1a-9d8f-0a1b2c3d4e5f")
_BULLET_PREFIX = re.compile(r"^\s*(?:[-*•▪◦·]|\d+[.)])\s*")
_WS = re.compile(r"\s+")


@dataclass(frozen=True)
class DerivedFact:
    id: uuid.UUID
    kind: FactKind
    owner_id: uuid.UUID | None
    ordinal: int
    text: str
    structured: dict[str, Any] = field(default_factory=dict)


def normalize(text: str) -> str:
    return _WS.sub(" ", text).strip()


def split_lines(text: str) -> list[str]:
    """Split free text into one entry per non-empty line, stripping bullet markers."""
    lines = (_BULLET_PREFIX.sub("", line) for line in text.splitlines())
    return [normalize(line) for line in lines if normalize(line)]


def fact_id(user_id: uuid.UUID, owner_id: uuid.UUID | None, kind: str, text: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, f"{user_id}|{owner_id}|{kind}|{normalize(text).casefold()}")


def assign_item_ids(profile: CandidateProfile) -> CandidateProfile:
    """Give every list item an id (keeping ids the client sent back)."""
    for items in (
        profile.education,
        profile.projects,
        profile.experience,
        profile.certifications,
        profile.achievements,
    ):
        for item in items:
            if item.id is None:
                item.id = uuid.uuid4()
    return profile


def derive_facts(user_id: uuid.UUID, profile: CandidateProfile) -> list[DerivedFact]:
    facts: dict[uuid.UUID, DerivedFact] = {}

    def add(
        kind: FactKind,
        owner_id: uuid.UUID | None,
        ordinal: int,
        text: str,
        structured: dict[str, Any] | None = None,
    ) -> None:
        text = normalize(text)
        if not text:
            return
        fid = fact_id(user_id, owner_id, kind, text)
        # Duplicate lines within one owner collapse to a single fact.
        facts.setdefault(fid, DerivedFact(fid, kind, owner_id, ordinal, text, structured or {}))

    add("summary", None, 0, profile.summary)

    for edu in profile.education:
        parts = [edu.degree]
        if edu.branch:
            parts.append(f"in {edu.branch}")
        if edu.institution:
            parts.append(f"at {edu.institution}")
        if edu.graduation_year:
            parts.append(f"({edu.graduation_year})")
        if edu.cgpa is not None:
            parts.append(f"with CGPA {edu.cgpa:g}/10")
        add(
            "education",
            edu.id,
            0,
            " ".join(parts),
            edu.model_dump(mode="json", exclude={"id"}),
        )

    for exp in profile.experience:
        exp_context: dict[str, Any] = {
            "role": exp.role,
            "organization": exp.organization,
            "employment_type": exp.employment_type,
            "start_date": exp.start_date,
            "end_date": exp.end_date,
        }
        for i, line in enumerate(split_lines(exp.description)):
            add("experience_bullet", exp.id, i, line, exp_context)

    for proj in profile.projects:
        proj_context: dict[str, Any] = {"project": proj.name, "technologies": proj.technologies}
        for i, line in enumerate(split_lines(proj.description)):
            add("project_description", proj.id, i, line, proj_context)
        for i, outcome in enumerate(proj.outcomes):
            add("project_outcome", proj.id, i, outcome, proj_context)

    ordinal = 0
    for category, skills in profile.skills.model_dump().items():
        for skill in skills:
            add("skill", None, ordinal, skill, {"category": category})
            ordinal += 1

    for cert in profile.certifications:
        text = cert.name + (f" — {cert.issuer}" if cert.issuer else "")
        if cert.year:
            text += f" ({cert.year})"
        add("certification", cert.id, 0, text, cert.model_dump(mode="json", exclude={"id"}))

    for ach in profile.achievements:
        add("achievement", ach.id, 0, ach.description, {"year": ach.year})

    return list(facts.values())
