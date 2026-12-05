"""API shapes for jobs, sources and discovery runs."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

RemoteType = Literal["onsite", "hybrid", "remote", "unknown"]
EmploymentType = Literal["full_time", "internship", "contract", "part_time", "temporary", "unknown"]


class JobSummary(BaseModel):
    id: uuid.UUID
    title: str
    company: str
    location_raw: str
    remote_type: RemoteType
    employment_type: EmploymentType
    experience_min: int | None
    experience_max: int | None
    posted_at: datetime | None
    first_seen_at: datetime
    status: Literal["open", "closed"]
    ats_type: str
    is_private: bool = Field(description="Imported by you; nobody else can see it.")


class PostingOut(BaseModel):
    connector: str
    source_name: str | None
    source_url: str
    apply_url: str | None
    is_active: bool
    first_seen_at: datetime
    last_seen_at: datetime


class JobDetail(JobSummary):
    locations: list[str]
    description_html: str | None = Field(description="Sanitized server-side; safe to render.")
    description_text: str
    apply_url: str | None
    last_seen_at: datetime
    postings: list[PostingOut]


class JobPage(BaseModel):
    items: list[JobSummary]
    total: int
    page: int
    page_size: int


class JobImportRequest(BaseModel):
    """Either ``url`` (a Greenhouse, Lever or Ashby job link) or the pasted job details."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    url: str | None = Field(default=None, max_length=2000)
    title: str | None = Field(default=None, max_length=300)
    company: str | None = Field(default=None, max_length=300)
    location: str = Field(default="", max_length=500)
    description: str | None = Field(default=None, max_length=50_000)
    apply_url: HttpUrl | None = None

    @model_validator(mode="after")
    def _one_mode(self) -> "JobImportRequest":
        manual = any([self.title, self.company, self.description])
        if self.url and manual:
            raise ValueError("Send either a job link or the pasted details, not both")
        if not self.url and not (self.title and self.company and self.description):
            raise ValueError("Paste a job link, or give the title, company and description")
        if self.description is not None and len(self.description) < 50:
            raise ValueError("The description is too short to be a job posting")
        return self


class JobImportResult(BaseModel):
    job: JobDetail
    created: bool = Field(description="False when this job was already in ApplyP.")


class ConnectorOut(BaseModel):
    name: str
    label: str
    access_method: str
    available: bool
    note: str | None = None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    name: str
    connector: str
    config: dict[str, Any]
    enabled: bool
    rate_limit_per_min: int
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    open_jobs: int = 0


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    connector: Literal["greenhouse", "lever", "ashby", "adzuna"]
    name: str = Field(min_length=1, max_length=200)
    config: dict[str, Any]
    enabled: bool = True
    rate_limit_per_min: int = Field(default=30, ge=1, le=120)


class SourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=120)


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID
    trigger: str
    status: Literal["queued", "running", "succeeded", "failed"]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    fetched: int
    created: int
    merged: int
    updated: int
    closed: int
    skipped: int
    error: str | None
