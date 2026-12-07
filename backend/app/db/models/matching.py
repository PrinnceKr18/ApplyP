"""What each job asks for, and how well each user fits each job."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class JobRequirements(TimestampMixin, Base):
    """Requirements read from a job description. One row per job, replaced when the
    description or the extractor changes."""

    __tablename__ = "job_requirements"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    extractor: Mapped[str] = mapped_column(String(16), nullable=False)  # llm | taxonomy
    extractor_version: Mapped[str] = mapped_column(String(32), nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128))
    required_skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preferred_skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    min_years: Mapped[int | None] = mapped_column(Integer)
    max_years: Mapped[int | None] = mapped_column(Integer)
    degree_levels: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    fields_of_study: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    graduation_year_min: Mapped[int | None] = mapped_column(Integer)
    graduation_year_max: Mapped[int | None] = mapped_column(Integer)
    eligibility_notes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    responsibilities: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # Extracted values that were dropped because the description doesn't support them.
    dropped: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class MatchResult(IdMixin, TimestampMixin, Base):
    __tablename__ = "match_results"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    # What the score was computed from; any change makes it stale.
    profile_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(32), nullable=False)
    requirements_key: Mapped[str] = mapped_column(String(128), nullable=False)
    overall: Mapped[int] = mapped_column(Integer, nullable=False)
    recommendation: Mapped[str] = mapped_column(String(16), nullable=False)  # strong|possible|poor
    components: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    matched_skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    missing_required: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    missing_preferred: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    eligibility_issues: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    explanation: Mapped[str | None] = mapped_column(Text)
    explanation_source: Mapped[str | None] = mapped_column(String(64))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_match_results_user_job"),
        Index("ix_match_results_user_overall", "user_id", "overall"),
    )
