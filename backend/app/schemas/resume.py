"""Resume parsing: the LLM output contract, the draft returned for review, and confirmation."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.profile import CandidateProfile

SkillCategory = Literal[
    "programming_languages",
    "ai_ml",
    "genai_agentic_ai",
    "web_backend",
    "databases",
    "tools",
    "other",
]


# ---- What the LLM must return (strict structured output). Every field is required;
# ---- "not in the resume" is expressed as null or an empty list, never a guess.


class XPersonal(BaseModel):
    full_name: str | None
    email: str | None
    phone: str | None
    location: str | None
    linkedin_url: str | None
    github_url: str | None
    portfolio_url: str | None


class XEducation(BaseModel):
    degree: str
    branch: str | None
    institution: str | None
    start_year: int | None
    graduation_year: int | None
    grade: float | None = Field(description="CGPA/GPA/percentage exactly as written")
    grade_scale: float | None = Field(description="10 for CGPA out of 10, 4, or 100 for %")


class XExperience(BaseModel):
    role: str
    organization: str | None
    employment_type: str | None
    start_date: str | None
    end_date: str | None
    bullets: list[str] = Field(description="Each responsibility/achievement, verbatim")


class XProject(BaseModel):
    name: str
    description: str | None
    technologies: list[str]
    repository_url: str | None
    demo_url: str | None
    outcomes: list[str]


class XSkill(BaseModel):
    name: str
    category: SkillCategory


class XCertification(BaseModel):
    name: str
    issuer: str | None
    year: int | None
    credential_url: str | None


class XAchievement(BaseModel):
    description: str
    year: int | None


class ResumeExtraction(BaseModel):
    personal: XPersonal
    summary: str | None
    education: list[XEducation]
    experience: list[XExperience]
    projects: list[XProject]
    skills: list[XSkill]
    certifications: list[XCertification]
    achievements: list[XAchievement]


# ---- API contracts


class UnverifiedValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(
        description="Where the value is in the profile, e.g. experience[0].description[2]"
    )
    value: str
    reason: str = ""


DraftStatus = Literal["queued", "running", "ready", "failed", "confirmed"]


class UploadAccepted(BaseModel):
    document_id: uuid.UUID
    draft_id: uuid.UUID
    status: DraftStatus


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    filename: str
    mime_type: str
    size_bytes: int
    created_at: datetime


class DraftOut(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    status: DraftStatus
    error: str | None = None
    provider: str | None = None
    model: str | None = None
    profile: CandidateProfile | None = None
    unverified: list[UnverifiedValue] = Field(
        default_factory=list,
        description="Values not found in the resume text. Fix or remove them, or accept each.",
    )
    notes: list[str] = Field(default_factory=list)


class DraftConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    profile: CandidateProfile
    accept_unverified: list[UnverifiedValue] = Field(
        default_factory=list,
        description="Values you confirm are true although they are not in the resume text.",
    )
