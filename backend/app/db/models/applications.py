"""Applications, the agent runs that prepare and submit them, and the user's approvals."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class Application(IdMixin, TimestampMixin, Base):
    """One job the user is applying to. One per user and job, so nobody applies twice."""

    __tablename__ = "applications"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="SET NULL")
    )
    # app/services/application_states.py
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="docs_review")
    job_title: Mapped[str] = mapped_column(String(300), nullable=False)
    company: Mapped[str] = mapped_column(String(300), nullable=False)
    apply_url: Mapped[str] = mapped_column(Text, nullable=False)
    resume_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("generated_documents.id", ondelete="SET NULL")
    )
    cover_letter_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("generated_documents.id", ondelete="SET NULL")
    )
    current_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payload_hash: Mapped[str | None] = mapped_column(String(64))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Whether the site showed a confirmation after submitting, and what it said.
    submit_confirmed: Mapped[bool | None] = mapped_column(Boolean)
    confirmation_text: Mapped[str | None] = mapped_column(Text)
    # agent: submitted by ApplyP after the user's approval; manual: the user applied outside
    # ApplyP and records it here to track it.
    submitted_via: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_applications_user_job"),
        Index("ix_applications_user_updated", "user_id", "updated_at"),
    )


class ApplicationAnswer(IdMixin, TimestampMixin, Base):
    """An answer the user gave for one field of one application (encrypted). Used for any
    field, including the sensitive ones the agent never answers itself."""

    __tablename__ = "application_answers"

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    field_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    field_key: Mapped[str] = mapped_column(String(64), nullable=False)
    answer_encrypted: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("application_id", "field_ref", name="uq_application_answers_field"),
    )


class AgentRun(IdMixin, TimestampMixin, Base):
    __tablename__ = "agent_runs"

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="fill")
    # queued | running | waiting_human | succeeded | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    langgraph_thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_agent_runs_application", "application_id", "created_at"),)


class AgentEvent(IdMixin, Base):
    """A user-visible line of the activity feed. ``payload`` never holds personal values."""

    __tablename__ = "agent_events"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(
        String(16), nullable=False
    )  # info | warning | success | error
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_agent_events_application_seq", "application_id", "seq"),)


class FormSnapshot(IdMixin, TimestampMixin, Base):
    """What one form step looked like after filling. Field values are personal, so the field
    list is encrypted with the user's key; the screenshot file is encrypted too."""

    __tablename__ = "form_snapshots"

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_url: Mapped[str] = mapped_column(Text, nullable=False)
    adapter: Mapped[str] = mapped_column(String(32), nullable=False)
    fields_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    screenshot_key: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (UniqueConstraint("run_id", "step_index", name="uq_form_snapshots_run_step"),)


class HumanIntervention(IdMixin, TimestampMixin, Base):
    __tablename__ = "human_interventions"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    # captcha | login | mfa | missing_answer | validation | no_form | no_submit
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    fields: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column(String(32))  # resumed | cancelled | expired


class ApplicationStatusHistory(IdMixin, Base):
    __tablename__ = "application_status_history"

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    from_state: Mapped[str | None] = mapped_column(String(32))
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(16), nullable=False)  # user | agent
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Approval(IdMixin, TimestampMixin, Base):
    """The user's approval of one filled form, bound to its payload hash (SubmissionGuard).

    Approving issues a single-use token, valid for a few minutes; only its SHA-256 is stored.
    The browser agent redeems it once, after re-filling the approved values, and may press the
    final submit button only if the form's hash still equals ``payload_hash``."""

    __tablename__ = "approvals"

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    fill_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    submit_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # pending | submitted | mismatch | expired | invalid | cancelled | failed
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (Index("ix_approvals_application", "application_id", "created_at"),)


class ApplicationNote(IdMixin, TimestampMixin, Base):
    """The user's own note on an application (encrypted: notes often hold names and numbers)."""

    __tablename__ = "application_notes"

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    body_encrypted: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (Index("ix_application_notes_application", "application_id", "created_at"),)


class Reminder(IdMixin, TimestampMixin, Base):
    """A follow-up the user wants to be reminded of (shown in the app when it is due)."""

    __tablename__ = "reminders"

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_reminders_user_due", "user_id", "done_at", "due_at"),)
