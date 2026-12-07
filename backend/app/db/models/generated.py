"""Tailored resumes, cover letters, and the user's saved answers to form questions."""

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


class GeneratedDocument(IdMixin, TimestampMixin, Base):
    """A tailored resume or cover letter for one job. ``content`` holds only text drawn from
    the profile's non-personal sections, each line with the fact ids it cites; the name and
    contact details are added when the file is rendered."""

    __tablename__ = "generated_documents"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # resume | cover_letter
    # queued | generating | draft | approved | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    profile_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    job_title: Mapped[str] = mapped_column(String(300), nullable=False)
    company: Mapped[str] = mapped_column(String(300), nullable=False)
    content: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_generated_documents_user_created", "user_id", "created_at"),)


class AnswerBankEntry(IdMixin, TimestampMixin, Base):
    """An answer the user wrote or approved, reused for the same question later. The answer
    is encrypted with the user's key."""

    __tablename__ = "answer_bank"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_question: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False)
    answer_encrypted: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "normalized_question", name="uq_answer_bank_user_question"),
    )
