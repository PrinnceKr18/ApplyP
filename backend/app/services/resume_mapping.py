"""Turns an LLM ResumeExtraction into a CandidateProfile, and checks a profile against the
resume text it came from."""

from typing import Any

from app.schemas.profile import (
    AchievementEntry,
    CandidateProfile,
    CertificationEntry,
    EducationEntry,
    ExperienceEntry,
    PersonalDetails,
    ProjectEntry,
    SkillGroups,
)
from app.schemas.resume import ResumeExtraction, UnverifiedValue
from app.services.grounding import SourceText, check


def _s(value: str | None) -> str:
    return (value or "").strip()


def _year(value: int | None) -> int | None:
    return value if value is not None and 1950 <= value <= 2100 else None


def extraction_to_profile(
    x: ResumeExtraction, base: CandidateProfile | None = None
) -> tuple[CandidateProfile, list[str]]:
    """Map the extraction onto a profile. Preferences come from ``base`` (the saved profile).

    Returns the profile and notes about anything that could not be carried over.
    """
    notes: list[str] = []
    education = []
    for e in x.education:
        cgpa = None
        if e.grade is not None:
            if (e.grade_scale in (None, 10)) and 0 <= e.grade <= 10:
                cgpa = e.grade
            else:
                notes.append(
                    f"Grade {e.grade:g} for '{e.degree}' is not on a 10-point scale; "
                    "it was not imported as CGPA. Add it manually if needed."
                )
        education.append(
            EducationEntry(
                degree=e.degree.strip() or "Unknown degree",
                branch=_s(e.branch),
                institution=_s(e.institution),
                start_year=_year(e.start_year),
                graduation_year=_year(e.graduation_year),
                cgpa=cgpa,
            )
        )

    skills: dict[str, list[str]] = {k: [] for k in SkillGroups.model_fields}
    for sk in x.skills:
        name = sk.name.strip()
        if name and name.casefold() not in {s.casefold() for s in skills[sk.category]}:
            skills[sk.category].append(name)

    profile = CandidateProfile(
        personal=PersonalDetails(
            full_name=_s(x.personal.full_name),
            email=_s(x.personal.email) if "@" in _s(x.personal.email) else "",
            phone=_s(x.personal.phone)[:32],
            current_location=_s(x.personal.location),
            linkedin_url=_s(x.personal.linkedin_url),
            github_url=_s(x.personal.github_url),
            portfolio_url=_s(x.personal.portfolio_url),
        ),
        summary=_s(x.summary),
        education=education,
        experience=[
            ExperienceEntry(
                role=e.role.strip() or "Unknown role",
                organization=_s(e.organization),
                employment_type=_s(e.employment_type)[:50],
                start_date=_s(e.start_date)[:20],
                end_date=_s(e.end_date)[:20],
                description="\n".join(b.strip() for b in e.bullets if b.strip()),
            )
            for e in x.experience
        ],
        projects=[
            ProjectEntry(
                name=p.name.strip() or "Untitled project",
                description=_s(p.description),
                technologies=[t.strip() for t in p.technologies if t.strip()],
                repository_url=_s(p.repository_url),
                demo_url=_s(p.demo_url),
                outcomes=[o.strip() for o in p.outcomes if o.strip()],
            )
            for p in x.projects
        ],
        skills=SkillGroups(**skills),
        certifications=[
            CertificationEntry(
                name=c.name.strip() or "Unnamed certification",
                issuer=_s(c.issuer),
                year=_year(c.year),
                credential_url=_s(c.credential_url),
            )
            for c in x.certifications
        ],
        achievements=[
            AchievementEntry(description=a.description.strip(), year=_year(a.year))
            for a in x.achievements
            if a.description.strip()
        ],
        preferences=base.preferences if base else CandidateProfile().preferences,
    )
    return profile, notes


def _groundable(profile: CandidateProfile) -> dict[str, Any]:
    """The parts of a profile that must come from the resume (no ids, no preferences)."""
    data = profile.model_dump(mode="json", exclude={"profile_version", "preferences"})
    for section in ("education", "projects", "experience", "certifications", "achievements"):
        for item in data[section]:
            item.pop("id", None)
            item.pop("status", None)
    for exp in data["experience"]:
        # Check each bullet on its own line.
        exp["description"] = [ln for ln in exp["description"].split("\n") if ln.strip()]
    return data


def unverified_values(profile: CandidateProfile, source_text: str) -> list[UnverifiedValue]:
    issues = check(_groundable(profile), SourceText(source_text))
    return [UnverifiedValue(path=i.path, value=i.value, reason=i.reason) for i in issues]


def unaccepted(
    issues: list[UnverifiedValue], accepted: list[UnverifiedValue]
) -> list[UnverifiedValue]:
    ok = {(a.path, a.value) for a in accepted}
    return [i for i in issues if (i.path, i.value) not in ok]
