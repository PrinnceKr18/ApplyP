import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ApplicationState = Literal[
    "docs_review",
    "filling",
    "waiting_human",
    "ready_for_review",
    "approved",
    "submitting",
    "submitted",
    "rejected_by_user",
    "failed",
    "withdrawn",
    # after submitting, recorded by the user
    "under_review",
    "interview",
    "offer",
    "rejected",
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


class ApprovalOut(BaseModel):
    id: uuid.UUID
    payload_hash: str
    created_at: datetime
    expires_at: datetime
    redeemed_at: datetime | None
    outcome: str = Field(
        description="pending | submitted | mismatch | expired | invalid | cancelled | failed"
    )
    detail: str


class ApproveIn(BaseModel):
    payload_hash: str = Field(
        min_length=64, max_length=64, description="The hash of the form you reviewed."
    )
    confirm: Literal[True] = Field(
        description="You reviewed every field and want ApplyP to submit this form."
    )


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
    required_gaps: list[str] = Field(
        default_factory=list, description="Required fields the form would be sent without."
    )
    approval: ApprovalOut | None = None
    submitted_at: datetime | None = None
    submitted_via: Literal["agent", "manual"] | None = Field(
        default=None,
        description="agent: by ApplyP with your approval; manual: you applied yourself",
    )
    submit_confirmed: bool | None = Field(
        default=None, description="Whether the site showed a confirmation after submitting."
    )
    confirmation_text: str | None = None
    deletable: bool = True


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
