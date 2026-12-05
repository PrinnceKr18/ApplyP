"""Candidate profile storage.

The profile document's sections are stored as validated JSONB; personal contact details are
encrypted with the user's data key. ``profile_facts`` is the normalized, citable layer that
document tailoring and fact-checking build on.
"""

import uuid
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin

EMBEDDING_DIM = 384


class CandidateProfileRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "candidate_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Encrypted JSON of PersonalDetails (AES-GCM, user data key, bound to this row).
    personal_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # Every other section of the CandidateProfile document.
    document: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class ProfileFact(TimestampMixin, Base):
    __tablename__ = "profile_facts"

    # Deterministic: uuid5(user, owner, kind, text). Unchanged facts keep their id across saves.
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    structured: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # Filled by the embedding job (M4). Null until then.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))

    __table_args__ = (Index("ix_profile_facts_user_id_kind", "user_id", "kind"),)
