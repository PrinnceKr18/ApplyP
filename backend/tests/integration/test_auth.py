"""Auth flows against the real database and Redis."""

import httpx2 as httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog, User, UserSession
from app.services.audit import verify_chain

pytestmark = pytest.mark.integration

EMAIL = "candidate@example.com"
PASSWORD = "correct-horse-battery"


async def _register(
    client: httpx.AsyncClient, email: str = EMAIL, password: str = PASSWORD
) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "accept_privacy_notice": True},
    )


async def test_register_signs_in_and_me_works(client: httpx.AsyncClient) -> None:
    r = await _register(client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["email"] == EMAIL
    assert "applyp_session" in client.cookies
    assert client.cookies["applyp_csrf"] == body["csrf_token"]

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == EMAIL


async def test_secrets_are_stored_only_as_hashes(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    r = await _register(client)
    user = (await db.execute(select(User))).scalar_one()
    session = (await db.execute(select(UserSession))).scalar_one()
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert session.token_hash != client.cookies["applyp_session"]
    assert session.csrf_hash != r.json()["csrf_token"]


async def test_duplicate_email_is_rejected_case_insensitively(client: httpx.AsyncClient) -> None:
    assert (await _register(client)).status_code == 201
    client.cookies.clear()
    r = await _register(client, email=EMAIL.upper())
    assert r.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"email": EMAIL, "password": PASSWORD, "accept_privacy_notice": False},
        {"email": EMAIL, "password": PASSWORD},
        {"email": EMAIL, "password": "short", "accept_privacy_notice": True},
        {"email": EMAIL, "password": "aaaaaaaaaaaa", "accept_privacy_notice": True},
        {"email": "not-an-email", "password": PASSWORD, "accept_privacy_notice": True},
    ],
)
async def test_invalid_registration_is_rejected(
    client: httpx.AsyncClient, payload: dict[str, object]
) -> None:
    r = await client.post("/api/v1/auth/register", json=payload)
    assert r.status_code == 422


async def test_login_success_and_generic_failures(client: httpx.AsyncClient) -> None:
    await _register(client)
    client.cookies.clear()

    wrong = await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "nope"})
    unknown = await client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": PASSWORD}
    )
    # Same status and message whether or not the account exists.
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()

    ok = await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert ok.status_code == 200
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_repeated_failures_are_throttled(client: httpx.AsyncClient) -> None:
    await _register(client)
    client.cookies.clear()
    for _ in range(3):  # limit set to 3 in conftest
        r = await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "bad"})
        assert r.status_code == 401
    # Even the correct password is refused while throttled.
    r = await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 429


async def test_writes_require_csrf_token(client: httpx.AsyncClient) -> None:
    csrf = (await _register(client)).json()["csrf_token"]

    assert (await client.post("/api/v1/auth/logout")).status_code == 403
    bad = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "forged"})
    assert bad.status_code == 403

    ok = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 204


async def test_logout_revokes_the_session(client: httpx.AsyncClient) -> None:
    csrf = (await _register(client)).json()["csrf_token"]
    token = client.cookies["applyp_session"]
    await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})

    # Replaying the old cookie must not work.
    client.cookies.set("applyp_session", token)
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_unauthenticated_requests_are_rejected(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    client.cookies.set("applyp_session", "made-up-token")
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_audit_chain_records_events_and_detects_tampering(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    await _register(client)
    client.cookies.clear()
    await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "bad"})
    await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})

    actions = (await db.execute(select(AuditLog.action).order_by(AuditLog.seq))).scalars().all()
    assert actions == ["auth.register", "auth.login_failed", "auth.login"]
    report = await verify_chain(db)
    assert report.ok and report.checked == 3

    # Normal writes cannot alter history ...
    with pytest.raises(DBAPIError, match="append-only"):
        await db.execute(text("UPDATE audit_log SET action = 'auth.login' WHERE seq = 2"))
    await db.rollback()

    # ... and if someone with owner rights bypasses the trigger, the chain exposes it.
    await db.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_no_update_delete"))
    await db.execute(text("UPDATE audit_log SET action = 'auth.login' WHERE seq = 2"))
    await db.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_no_update_delete"))
    await db.commit()
    tampered = await verify_chain(db)
    assert not tampered.ok
    assert tampered.first_bad_seq == 2
