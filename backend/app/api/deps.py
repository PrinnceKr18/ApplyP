"""Shared FastAPI dependencies: database session, current user, CSRF enforcement."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.rate_limit import RedisFailureLimiter
from app.core.redis import get_redis
from app.db.models.user import User, UserSession
from app.db.session import get_db
from app.services import auth as auth_service

SESSION_COOKIE = "applyp_session"
CSRF_COOKIE = "applyp_csrf"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

DbSession = Annotated[AsyncSession, Depends(get_db)]


@dataclass(frozen=True)
class AuthContext:
    user: User
    session: UserSession


async def get_auth_context(request: Request, db: DbSession) -> AuthContext:
    token = request.cookies.get(SESSION_COOKIE)
    resolved = await auth_service.resolve_session(db, token) if token else None
    if resolved is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    user, session = resolved
    # Cookie-authenticated writes must carry the CSRF token bound to this session.
    if request.method not in SAFE_METHODS and not auth_service.csrf_matches(
        session, request.headers.get(CSRF_HEADER)
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or invalid CSRF token")
    return AuthContext(user=user, session=session)


Auth = Annotated[AuthContext, Depends(get_auth_context)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_login_limiters() -> tuple[RedisFailureLimiter, RedisFailureLimiter]:
    redis = get_redis()
    s = get_settings()
    return (
        RedisFailureLimiter(
            redis,
            namespace="login-email",
            max_failures=s.login_max_failures_per_email,
            window_s=s.login_failure_window_s,
        ),
        RedisFailureLimiter(
            redis,
            namespace="login-ip",
            max_failures=s.login_max_failures_per_ip,
            window_s=s.login_failure_window_s,
        ),
    )


LoginLimiters = Annotated[
    tuple[RedisFailureLimiter, RedisFailureLimiter], Depends(get_login_limiters)
]


async def require_admin(ctx: Auth) -> AuthContext:
    if ctx.user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can do this")
    return ctx


AdminAuth = Annotated[AuthContext, Depends(require_admin)]
