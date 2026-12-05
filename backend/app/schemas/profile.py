"""Validated candidate-profile document (the API contract and the stored shape).

Ported from the prototype and extended in M1. Every list item carries a server-assigned ``id``
so facts derived from it (see app.services.profile_facts) keep stable identities.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_MAX_ITEMS = 100


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PersonalDetails(StrictModel):
    """Stored encrypted with the user's data key."""

    full_name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=254)
    phone: str = Field(default="", max_length=32)
    current_location: str = Field(default="India", max_length=200)
    portfolio_url: str = Field(default="", max_length=500)
    linkedin_url: str = Field(default="", max_length=500)
    github_url: str = Field(default="", max_length=500)

    @field_validator("email")
    @classmethod
    def valid_email_if_provided(cls, value: str) -> str:
        if value and ("@" not in value or "." not in value.split("@")[-1]):
            raise ValueError("Please enter a valid email address")
        return value


class Item(StrictModel):
    id: uuid.UUID | None = Field(
        default=None, description="Assigned by the server; send it back to keep the item."
    )


class EducationEntry(Item):
    degree: str = Field(min_length=1, max_length=200)
    branch: str = Field(default="", max_length=200)
    institution: str = Field(default="", max_length=300)
    start_year: int | None = None
    graduation_year: int | None = None
    cgpa: float | None = None
    status: str = Field(default="", max_length=50)

    @field_validator("graduation_year", "start_year")
    @classmethod
    def valid_year(cls, value: int | None) -> int | None:
        if value is not None and not 1950 <= value <= 2100:
            raise ValueError("year must be between 1950 and 2100")
        return value

    @field_validator("cgpa")
    @classmethod
    def valid_cgpa(cls, value: float | None) -> float | None:
        if value is not None and not 0 <= value <= 10:
            raise ValueError("cgpa must be between 0 and 10")
        return value


class ProjectEntry(Item):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    technologies: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    repository_url: str = Field(default="", max_length=500)
    demo_url: str = Field(default="", max_length=500)
    outcomes: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)


class ExperienceEntry(Item):
    role: str = Field(min_length=1, max_length=200)
    organization: str = Field(default="", max_length=300)
    employment_type: str = Field(default="", max_length=50)
    start_date: str = Field(default="", max_length=20, description="YYYY-MM or YYYY")
    end_date: str = Field(default="", max_length=20, description="YYYY-MM, YYYY or 'present'")
    description: str = Field(
        default="", max_length=6000, description="One achievement or responsibility per line."
    )


class CertificationEntry(Item):
    name: str = Field(min_length=1, max_length=300)
    issuer: str = Field(default="", max_length=300)
    year: int | None = None
    credential_url: str = Field(default="", max_length=500)


class AchievementEntry(Item):
    description: str = Field(min_length=1, max_length=1000)
    year: int | None = None


class SkillGroups(StrictModel):
    programming_languages: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    ai_ml: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    genai_agentic_ai: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    web_backend: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    databases: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    tools: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    other: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)


EmploymentType = Literal["full_time", "internship", "contract", "part_time"]
WorkMode = Literal["onsite", "hybrid", "remote"]


def _default_employment_types() -> list[EmploymentType]:
    return ["full_time"]


def _default_work_modes() -> list[WorkMode]:
    return ["onsite", "hybrid", "remote"]


class JobPreferences(StrictModel):
    target_roles: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    locations: list[str] = Field(default_factory=lambda: ["India"], max_length=_MAX_ITEMS)
    experience_level: Literal[
        "Fresher / Entry-level", "0-2 years", "2-4 years", "All experience levels"
    ] = "Fresher / Entry-level"
    employment_types: list[EmploymentType] = Field(default_factory=_default_employment_types)
    work_modes: list[WorkMode] = Field(default_factory=_default_work_modes)
    job_sources: list[str] = Field(default_factory=list, max_length=_MAX_ITEMS)
    # Every application needs explicit approval; this cannot be set to anything else.
    application_policy: Literal["review_required"] = "review_required"


class CandidateProfile(StrictModel):
    profile_version: Literal["1.0"] = "1.0"
    personal: PersonalDetails = Field(default_factory=PersonalDetails)
    summary: str = Field(default="", max_length=2000)
    education: list[EducationEntry] = Field(default_factory=list, max_length=_MAX_ITEMS)
    skills: SkillGroups = Field(default_factory=SkillGroups)
    projects: list[ProjectEntry] = Field(default_factory=list, max_length=_MAX_ITEMS)
    experience: list[ExperienceEntry] = Field(default_factory=list, max_length=_MAX_ITEMS)
    certifications: list[CertificationEntry] = Field(default_factory=list, max_length=_MAX_ITEMS)
    achievements: list[AchievementEntry] = Field(default_factory=list, max_length=_MAX_ITEMS)
    preferences: JobPreferences = Field(default_factory=JobPreferences)


class ProfileOut(BaseModel):
    revision: int = Field(description="Increments on every save; send it back when saving.")
    profile: CandidateProfile


class ProfileSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(
        ge=0, description="Revision you edited (0 for a new profile). Stale edits get 409."
    )
    profile: CandidateProfile


FactKind = Literal[
    "summary",
    "education",
    "experience_bullet",
    "project_description",
    "project_outcome",
    "skill",
    "certification",
    "achievement",
]


class ProfileFactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: FactKind
    owner_id: uuid.UUID | None
    text: str
    structured: dict[str, object]
