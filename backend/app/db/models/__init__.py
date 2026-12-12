"""ORM models. Import every model module here so Alembic autogenerate can see it."""

from app.db.base import Base
from app.db.models.applications import (
    AgentEvent,
    AgentRun,
    Application,
    ApplicationAnswer,
    ApplicationNote,
    ApplicationStatusHistory,
    Approval,
    FormSnapshot,
    HumanIntervention,
    Reminder,
)
from app.db.models.audit import AuditLog
from app.db.models.document import Document, ResumeDraft
from app.db.models.generated import AnswerBankEntry, GeneratedDocument
from app.db.models.jobs import Company, DiscoveryRun, Job, JobPosting, JobSource
from app.db.models.matching import JobRequirements, MatchResult
from app.db.models.profile import CandidateProfileRow, ProfileFact
from app.db.models.user import User, UserRole, UserSession

__all__ = [
    "AgentEvent",
    "AgentRun",
    "Application",
    "ApplicationAnswer",
    "ApplicationNote",
    "Approval",
    "Reminder",
    "ApplicationStatusHistory",
    "FormSnapshot",
    "HumanIntervention",
    "AnswerBankEntry",
    "AuditLog",
    "Base",
    "CandidateProfileRow",
    "Company",
    "DiscoveryRun",
    "Document",
    "GeneratedDocument",
    "Job",
    "JobPosting",
    "JobRequirements",
    "JobSource",
    "MatchResult",
    "ProfileFact",
    "ResumeDraft",
    "User",
    "UserRole",
    "UserSession",
]
