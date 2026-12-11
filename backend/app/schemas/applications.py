import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ApplicationState = Literal[
    "docs_review", "filling", "waiting_human", "ready_for_review", "failed", "withdrawn"
]
RunStatus = Literal["queued", "running", "waiting_human", "succeeded", "failed", "cancelled"]


class ApplicationCreate(BaseModel):
    job_id: uuid.UUID


class PracticeCreate(BaseModel):
    mock_id: str = Field(max_length=64)


class MockJobOut(BaseModel):
    id: str
    title: str
    company: str
    teaches: str


class AgentRunOut(BaseModel):
    id: uuid.UUID
    status: RunStatus
    attempt: int
    error_code: str | None
    error_detail: str | None
    started_at: datetime | None
    ended_at: datetime | None


class InterventionField(BaseModel):
    ref: str
    label: str
    key: str
    type: str
    required: bool
    note: str
    options: list[str] = Field(
        default_factory=list, description="Choices, for select / radio fields."
    )


class InterventionOut(BaseModel):
    id: uuid.UUID
    reason: str = Field(
        description="captcha | login | mfa | missing_answer | validation | no_form | no_submit"
    )
    detail: str
    fields: list[InterventionField]
    created_at: datetime


class StepField(BaseModel):
    ref: str
    label: str
    type: str
    required: bool
    section: str
    key: str
    mapped_by: str
    status: str = Field(description="filled | needs_user | skipped | left_for_user")
    source: str = Field(description="profile | document | ai | answer_bank | user | none")
    display: str
    note: str
    fact_ids: list[str]
    verified: bool | None
    options: list[str] = Field(default_factory=list)


class StepOut(BaseModel):
    step_index: int
    page_url: str
    adapter: str
    fields: list[StepField]
    has_screenshot: bool


class ApplicationSummary(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID | None
    job_title: str
    company: str
    state: ApplicationState
    updated_at: datetime


class ApplicationDetail(ApplicationSummary):
    apply_url: str
    resume_document_id: uuid.UUID | None
    cover_letter_document_id: uuid.UUID | None
    approved_documents: dict[str, uuid.UUID] = Field(
        description="The newest approved resume / cover letter for this job, by kind."
    )
    run: AgentRunOut | None
    intervention: InterventionOut | None
    steps: list[StepOut]
    payload_hash: str | None
    live_view: bool = Field(description="Whether the live browser view is open for this run.")


class EventOut(BaseModel):
    seq: int
    level: str
    message: str
    payload: dict[str, Any]
    created_at: datetime


class FieldAnswer(BaseModel):
    field_ref: str = Field(max_length=500)
    question: str = Field(max_length=2000)
    field_key: str = Field(max_length=64)
    answer: str = Field(min_length=1, max_length=4000)


class AnswersIn(BaseModel):
    answers: list[FieldAnswer] = Field(min_length=1, max_length=50)
    resume: bool = Field(default=True, description="Resume the agent after saving.")
