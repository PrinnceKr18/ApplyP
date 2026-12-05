"""Auth endpoints. Sessions use an httpOnly cookie plus a per-session CSRF token."""

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.api.deps import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    Auth,
    DbSession,
    LoginLimiters,
    client_ip,
)
from app.core.config import get_settings
from app.schemas.auth import LoginRequest, RegisterRequest, SessionOut, UserOut
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookies(response: Response, issued: auth_service.IssuedSession) -> None:
    secure = get_settings().secure_cookies
    max_age = int(auth_service.SESSION_TTL.total_seconds())
    response.set_cookie(
        SESSION_COOKIE,
        issued.session_token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    # Readable by the frontend so it can echo the token in the X-CSRF-Token header.
    response.set_cookie(
        CSRF_COOKIE,
        issued.csrf_token,
        max_age=max_age,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def _session_out(issued: auth_service.IssuedSession) -> SessionOut:
    return SessionOut(
        user=UserOut.model_validate(issued.user),
        csrf_token=issued.csrf_token,
        expires_at=issued.expires_at,
    )


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=SessionOut)
async def register(
    body: RegisterRequest, request: Request, response: Response, db: DbSession
) -> SessionOut:
    try:
        issued = await auth_service.register(
            db,
            email=str(body.email).lower(),
            password=body.password,
            user_agent=request.headers.get("user-agent"),
        )
    except auth_service.EmailAlreadyRegisteredError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email exists") from exc
    _set_session_cookies(response, issued)
    return _session_out(issued)


@router.post("/login", response_model=SessionOut)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    limiters: LoginLimiters,
) -> SessionOut:
    email_limiter, ip_limiter = limiters
    try:
        issued = await auth_service.login(
            db,
            email=str(body.email),
            password=body.password,
            user_agent=request.headers.get("user-agent"),
            client_ip=client_ip(request),
            email_limiter=email_limiter,
            ip_limiter=ip_limiter,
        )
    except auth_service.TooManyAttemptsError as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again later."
        ) from exc
    except auth_service.InvalidCredentialsError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password") from exc
    _set_session_cookies(response, issued)
    return _session_out(issued)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(ctx: Auth, db: DbSession, response: Response) -> Response:
    await auth_service.logout(db, ctx.session)
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_session_cookies(response)
    return response


@router.get("/me", response_model=UserOut)
async def me(ctx: Auth) -> UserOut:
    return UserOut.model_validate(ctx.user)
