"""Profile API against the real database: encryption, revisions, facts, user isolation."""

import uuid
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CandidateProfileRow, ProfileFact, User

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"


async def _signed_in(client: httpx.AsyncClient, email: str) -> str:
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "accept_privacy_notice": True},
    )
    assert r.status_code == 201, r.text
    csrf: str = r.json()["csrf_token"]
    return csrf


def _doc() -> dict[str, Any]:
    return {
        "personal": {"full_name": "Asha Verma", "email": "asha@example.com", "phone": "9876543210"},
        "summary": "Aspiring GenAI engineer.",
        "experience": [
            {
                "role": "ML Intern",
                "organization": "Acme",
                "description": "Built a RAG pipeline\nWrote tests",
            }
        ],
        "skills": {"programming_languages": ["Python"]},
        "preferences": {"target_roles": ["AI Engineer"]},
    }


async def _save(
    client: httpx.AsyncClient, csrf: str, doc: dict[str, Any], revision: int
) -> httpx.Response:
    return await client.put(
        "/api/v1/profile",
        json={"expected_revision": revision, "profile": doc},
        headers={"X-CSRF-Token": csrf},
    )


async def test_profile_lifecycle(client: httpx.AsyncClient) -> None:
    csrf = await _signed_in(client, "a@example.com")
    assert (await client.get("/api/v1/profile")).status_code == 404

    r = await _save(client, csrf, _doc(), 0)
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["revision"] == 1
    exp_id = saved["profile"]["experience"][0]["id"]
    assert uuid.UUID(exp_id)

    got = (await client.get("/api/v1/profile")).json()
    assert got == saved
    assert got["profile"]["personal"]["full_name"] == "Asha Verma"


async def test_personal_details_are_encrypted_at_rest(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    csrf = await _signed_in(client, "a@example.com")
    await _save(client, csrf, _doc(), 0)

    row = (await db.execute(select(CandidateProfileRow))).scalar_one()
    assert "Asha" not in row.personal_encrypted
    assert "9876543210" not in row.personal_encrypted
    assert "personal" not in row.document
    user = (await db.execute(select(User))).scalar_one()
    assert user.wrapped_data_key  # per-user key exists, stored wrapped


async def test_stale_revision_is_rejected(client: httpx.AsyncClient) -> None:
    csrf = await _signed_in(client, "a@example.com")
    assert (await _save(client, csrf, _doc(), 0)).status_code == 200
    assert (await _save(client, csrf, _doc(), 1)).status_code == 200
    stale = await _save(client, csrf, _doc(), 1)
    assert stale.status_code == 409


async def test_facts_follow_edits_and_keep_ids_for_unchanged_text(
    client: httpx.AsyncClient,
) -> None:
    csrf = await _signed_in(client, "a@example.com")
    saved = (await _save(client, csrf, _doc(), 0)).json()
    facts1 = {f["text"]: f["id"] for f in (await client.get("/api/v1/profile/facts")).json()}
    assert {"Built a RAG pipeline", "Wrote tests", "Python"} <= facts1.keys()

    doc = saved["profile"]  # includes server-assigned item ids
    doc["experience"][0]["description"] = "Built a RAG pipeline\nWrote integration tests"
    assert (await _save(client, csrf, doc, 1)).status_code == 200
    facts2 = {f["text"]: f["id"] for f in (await client.get("/api/v1/profile/facts")).json()}

    assert facts2["Built a RAG pipeline"] == facts1["Built a RAG pipeline"]
    assert "Wrote tests" not in facts2
    assert "Wrote integration tests" in facts2


async def test_users_cannot_see_each_others_profiles(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    csrf_a = await _signed_in(client, "a@example.com")
    await _save(client, csrf_a, _doc(), 0)

    client.cookies.clear()
    await _signed_in(client, "b@example.com")
    assert (await client.get("/api/v1/profile")).status_code == 404
    assert (await client.get("/api/v1/profile/facts")).json() == []

    # B's data key is different from A's.
    keys = (await db.execute(select(User.wrapped_data_key))).scalars().all()
    assert len(set(keys)) == len(keys)


async def test_review_policy_cannot_be_relaxed(client: httpx.AsyncClient) -> None:
    csrf = await _signed_in(client, "a@example.com")
    doc = _doc()
    doc["preferences"]["application_policy"] = "auto_submit"
    assert (await _save(client, csrf, doc, 0)).status_code == 422


async def test_saving_requires_csrf(client: httpx.AsyncClient) -> None:
    await _signed_in(client, "a@example.com")
    r = await client.put("/api/v1/profile", json={"expected_revision": 0, "profile": _doc()})
    assert r.status_code == 403


async def test_deleting_a_user_removes_profile_and_facts(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    csrf = await _signed_in(client, "a@example.com")
    await _save(client, csrf, _doc(), 0)
    user = (await db.execute(select(User))).scalar_one()
    await db.delete(user)
    await db.commit()
    assert (await db.execute(select(CandidateProfileRow))).first() is None
    assert (await db.execute(select(ProfileFact))).first() is None
