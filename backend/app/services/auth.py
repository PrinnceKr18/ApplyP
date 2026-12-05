"""Registration, login, session lookup and logout."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import FailureLimiter
from app.core.security import (
    hash_password,
    hash_token,
    new_token,
    password_needs_rehash,
    tokens_equal,
    verify_password,
)
from app.db.models.user import User, UserSession
from app.schemas.auth import PRIVACY_NOTICE_VERSION
from app.services import audit

SESSION_TTL = timedelta(days=14)
# Avoid a write on every request: last_seen_at is refreshed at most this often.
LAST_SEEN_RESOLUTION = timedelta(minutes=5)


class EmailAlreadyRegisteredError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class TooManyAttemptsError(Exception):
    pass


@dataclass(frozen=True)
class IssuedSession:
    user: User
    session_token: str
    csrf_token: str
    expires_at: datetime


def _now() -> datetime:
    return datetime.now(UTC)


async def _issue_session(db: AsyncSession, user: User, user_agent: str | None) -> IssuedSession:
    token, csrf = new_token(), new_token()
    now = _now()
    row = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        csrf_hash=hash_token(csrf),
        expires_at=now + SESSION_TTL,
        last_seen_at=now,
        user_agent=(user_agent or "")[:256] or None,
    )
    db.add(row)
    await db.flush()
    return IssuedSession(user=user, session_token=token, csrf_token=csrf, expires_at=row.expires_at)


async def register(
    db: AsyncSession, *, email: str, password: str, user_agent: str | None
) -> IssuedSession:
    user = User(
        email=email,
        password_hash=hash_password(password),
        privacy_consent_at=_now(),
        privacy_notice_version=PRIVACY_NOTICE_VERSION,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise EmailAlreadyRegisteredError from exc
    issued = await _issue_session(db, user, user_agent)
    await audit.record(
        db,
        action="auth.register",
        user_id=user.id,
        entity_type="user",
        entity_id=str(user.id),
        details={"privacy_notice_version": PRIVACY_NOTICE_VERSION},
    )
    await db.commit()
    return issued


async def login(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    user_agent: str | None,
    client_ip: str,
    email_limiter: FailureLimiter,
    ip_limiter: FailureLimiter,
) -> IssuedSession:
    email_key = email.strip().lower()
    if await email_limiter.is_blocked(email_key) or await ip_limiter.is_blocked(client_ip):
        raise TooManyAttemptsError

    user = (await db.execute(select(User).where(User.email == email_key))).scalar_one_or_none()
    valid = verify_password(user.password_hash if user else None, password)
    if not valid or user is None or not user.is_active:
        await email_limiter.register_failure(email_key)
        await ip_limiter.register_failure(client_ip)
        await audit.record(
            db,
            action="auth.login_failed",
            user_id=user.id if user else None,
            details={"reason": "inactive" if (valid and user) else "bad_credentials"},
        )
        await db.commit()
        raise InvalidCredentialsError

    await email_limiter.reset(email_key)
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    issued = await _issue_session(db, user, user_agent)
    await audit.record(db, action="auth.login", user_id=user.id)
    await db.commit()
    return issued


async def resolve_session(db: AsyncSession, session_token: str) -> tuple[User, UserSession] | None:
    """Return the active (user, session) for a token, or None if invalid/expired/revoked."""
    now = _now()
    row = (
        await db.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(
                UserSession.token_hash == hash_token(session_token),
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
                User.is_active.is_(True),
            )
        )
    ).one_or_none()
    if row is None:
        return None
    session, user = row
    if now - session.last_seen_at > LAST_SEEN_RESOLUTION:
        session.last_seen_at = now
        await db.commit()
    return user, session


def csrf_matches(session: UserSession, csrf_token: str | None) -> bool:
    return bool(csrf_token) and tokens_equal(session.csrf_hash, hash_token(csrf_token or ""))


async def logout(db: AsyncSession, session: UserSession) -> None:
    await db.execute(
        update(UserSession).where(UserSession.id == session.id).values(revoked_at=_now())
    )
    await audit.record(db, action="auth.logout", user_id=session.user_id)
    await db.commit()


async def revoke_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
