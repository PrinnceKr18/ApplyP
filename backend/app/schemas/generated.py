"""API shapes for tailored documents, form questions and the answer bank."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

DocumentKind = Literal["resume", "cover_letter"]
DocumentStatus = Literal["queued", "generating", "draft", "approved", "failed"]


class GenerateRequest(BaseModel):
    kind: DocumentKind


class CitedFact(BaseModel):
    id: str
    text: str
    kind: str


class GeneratedSummary(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID | None
    kind: DocumentKind
    status: DocumentStatus
    job_title: str
    company: str
    created_at: datetime
    approved_at: datetime | None
    mode: str | None = Field(description="'ai' or 'rules' (your own lines, reordered)")
    error: str | None


class GeneratedDetail(GeneratedSummary):
    content: dict[str, Any] | None
    original: dict[str, Any] | None = Field(
        description="Your profile's own lines in the same shape, for comparison."
    )
    citations: dict[str, CitedFact] = Field(description="Every fact the document cites, by id.")
    missing_facts: list[str] = Field(
        description="Cited facts no longer in your profile. Regenerate before approving."
    )
    report: dict[str, Any] = Field(description="What the fact check removed, and why.")
    profile_changed: bool


QuestionCategory = Literal[
    "salary",
    "notice_availability",
    "work_authorization",
    "demographic",
    "legal_consent",
    "motivation",
    "project_experience",
    "suitability",
    "other",
]


class QuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    job_id: uuid.UUID | None = None


class AnswerSentence(BaseModel):
    text: str
    facts: list[CitedFact]
    job_quote: str | None


class QuestionAnswer(BaseModel):
    category: QuestionCategory
    sensitive: bool
    status: Literal["answered", "needs_you"]
    source: Literal["answer_bank", "ai"] | None
    answer: str | None
    sentences: list[AnswerSentence] = Field(description="AI answers: each sentence's sources.")
    bank_entry_id: uuid.UUID | None = None
    note: str = Field(description="Why it was answered this way, or what you need to do.")


class AnswerIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    answer: str = Field(min_length=1, max_length=4000)
    category: QuestionCategory | None = Field(
        default=None, description="Worked out from the question if not given."
    )


class AnswerOut(BaseModel):
    id: uuid.UUID
    question: str
    category: QuestionCategory
    is_sensitive: bool
    answer: str
    updated_at: datetime
