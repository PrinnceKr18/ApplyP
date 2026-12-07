"""API shapes for match results, recommendations and skill gaps."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.jobs import JobSummary

Recommendation = Literal["strong", "possible", "poor"]

DISCLAIMER = (
    "This score is a guide computed from your profile and the job description. It does not "
    "guarantee you meet the employer's criteria. Check the original posting."
)


class ComponentOut(BaseModel):
    key: str
    label: str
    weight: float
    score: float | None = Field(description="0-100, or null when it couldn't be assessed")
    detail: str


class RequirementsOut(BaseModel):
    extractor: Literal["llm", "taxonomy"]
    required_skills: list[str]
    preferred_skills: list[str]
    min_years: int | None
    max_years: int | None
    degree_levels: list[str]
    fields_of_study: list[str]
    graduation_year_min: int | None
    graduation_year_max: int | None
    eligibility_notes: list[str]
    responsibilities: list[str]
    dropped: list[str] = Field(description="Extracted items removed: not in the description.")


class FactRef(BaseModel):
    id: str
    text: str


class Strength(BaseModel):
    point: str
    facts: list[FactRef]


class ExplanationOut(BaseModel):
    summary: str
    strengths: list[Strength]
    gaps: list[str]
    source: str = Field(description="'rules', or 'ai:<provider>' when an LLM wrote it")


class MatchOut(BaseModel):
    job: JobSummary
    overall: int
    recommendation: Recommendation
    components: list[ComponentOut]
    matched_skills: list[str]
    missing_required: list[str]
    missing_preferred: list[str]
    eligibility_issues: list[str]
    requirements: RequirementsOut
    explanation: ExplanationOut
    computed_at: datetime
    scoring_version: str
    disclaimer: str = DISCLAIMER


class RecommendationItem(BaseModel):
    job: JobSummary
    overall: int
    recommendation: Recommendation
    matched_skills: list[str]
    missing_required: list[str]
    eligibility_issues: list[str]


class RefreshStatus(BaseModel):
    status: Literal["idle", "queued", "running", "done", "failed"]
    total: int = 0
    done: int = 0
    message: str | None = None
    finished_at: datetime | None = None


class RecommendationPage(BaseModel):
    items: list[RecommendationItem]
    total: int
    page: int
    page_size: int
    refresh: RefreshStatus
    needs_refresh: bool = Field(
        description="Your profile or the scoring changed since these were computed."
    )


class SkillCount(BaseModel):
    skill: str
    jobs: int
    examples: list[str]


class GapsOut(BaseModel):
    based_on: int = Field(description="How many of your best matches this is based on.")
    missing: list[SkillCount]
    in_demand_you_have: list[SkillCount]
