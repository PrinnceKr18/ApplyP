"""Validated candidate-profile models."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

class PersonalDetails(StrictModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    current_location: str = "India"
    portfolio_url: str = ""
    linkedin_url: str = ""
    github_url: str = ""

    @field_validator("email")
    @classmethod
    def valid_email_if_provided(cls, value):
        value = value.strip()
        if value and ("@" not in value or "." not in value.split("@")[-1]):
            raise ValueError("Please enter a valid email address")
        return value

class EducationEntry(StrictModel):
    degree: str
    branch: str = ""
    institution: str = ""
    graduation_year: int | None = None
    cgpa: float | None = None
    status: str = ""

    @field_validator("graduation_year")
    @classmethod
    def valid_year(cls, value):
        if value is not None and not 1950 <= value <= 2100:
            raise ValueError("graduation_year must be between 1950 and 2100")
        return value

    @field_validator("cgpa")
    @classmethod
    def valid_cgpa(cls, value):
        if value is not None and not 0 <= value <= 10:
            raise ValueError("cgpa must be between 0 and 10")
        return value

class ProjectEntry(StrictModel):
    name: str
    description: str = ""
    technologies: list[str] = Field(default_factory=list)
    repository_url: str = ""
    demo_url: str = ""
    outcomes: list[str] = Field(default_factory=list)

class ExperienceEntry(StrictModel):
    role: str
    organization: str = ""
    employment_type: str = ""
    start_date: str = ""
    end_date: str = ""
    description: str = ""

class SkillGroups(StrictModel):
    programming_languages: list[str] = Field(default_factory=list)
    ai_ml: list[str] = Field(default_factory=list)
    genai_agentic_ai: list[str] = Field(default_factory=list)
    web_backend: list[str] = Field(default_factory=list)
    databases: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    other: list[str] = Field(default_factory=list)

class JobPreferences(StrictModel):
    target_roles: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=lambda: ["India"])
    experience_level: Literal["Fresher / Entry-level", "0-2 years", "2-4 years", "All experience levels"] = "Fresher / Entry-level"
    job_sources: list[str] = Field(default_factory=list)
    application_policy: Literal["review_required"] = "review_required"

class CandidateProfile(StrictModel):
    profile_version: str = "1.0"
    personal: PersonalDetails = Field(default_factory=PersonalDetails)
    education: list[EducationEntry] = Field(default_factory=list)
    skills: SkillGroups = Field(default_factory=SkillGroups)
    projects: list[ProjectEntry] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    preferences: JobPreferences = Field(default_factory=JobPreferences)
