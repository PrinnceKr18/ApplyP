"""Tracking (M8): statuses after submitting, notes, reminders, the tracker, analytics, audit."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.applications import ApplicationState

TrackedState = Literal["under_review", "interview", "offer", "rejected"]


class StatusIn(BaseModel):
    state: TrackedState
    note: str = Field(default="", max_length=500)


class MarkAppliedIn(BaseModel):
    job_id: uuid.UUID
    applied_at: datetime | None = Field(default=None, description="When you applied; default now")


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class NoteOut(BaseModel):
    id: uuid.UUID
    body: str
    created_at: datetime


class ReminderIn(BaseModel):
    title: str = Field(default="Follow up", max_length=200)
    due_at: datetime


class ReminderDoneIn(BaseModel):
    done: bool


class ReminderOut(BaseModel):
    id: uuid.UUID
    application_id: uuid.UUID
    title: str
    due_at: datetime
    done_at: datetime | None
    due: bool = Field(description="Not done and its time has come")
    job_title: str
    company: str


class TimelineItemOut(BaseModel):
    at: datetime
    kind: Literal["status", "note", "approval", "reminder"]
    title: str
    detail: str
    actor: str


class TrackerRow(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID | None
    job_title: str
    company: str
    location: str
    source: str
    state: ApplicationState
    submitted_at: datetime | None
    submitted_via: Literal["agent", "manual"] | None
    updated_at: datetime
    next_reminder: datetime | None
    notes: int


class FunnelStep(BaseModel):
    label: str
    count: int


class WeekCount(BaseModel):
    week_start: str
    submitted: int


class SourceStats(BaseModel):
    source: str
    submitted: int
    responded: int
    interviews: int


class AnalyticsOut(BaseModel):
    total: int
    by_state: dict[str, int]
    funnel: list[FunnelStep]
    submitted: int
    responded: int
    interviews: int
    offers: int
    response_rate: float | None = Field(description="Heard back / submitted; null with none sent")
    interview_rate: float | None
    median_days_to_response: float | None
    weekly: list[WeekCount]
    by_source: list[SourceStats]
    reminders_due: int


class AuditEntryOut(BaseModel):
    seq: int
    at: datetime
    actor: str
    action: str
    entity_type: str | None
    entity_id: str | None
    details: dict[str, Any]


class AuditOut(BaseModel):
    entries: list[AuditEntryOut]
    next_before: int | None = Field(description="Pass as ?before= for older entries")


class ChainOut(BaseModel):
    ok: bool
    checked: int
    first_bad_seq: int | None


class PasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class DeleteAccountIn(PasswordIn):
    confirm: Literal["DELETE"] = Field(description='Type "DELETE" to confirm')
