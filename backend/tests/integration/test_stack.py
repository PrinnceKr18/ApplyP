"""Readiness against the real docker compose stack (`pytest -m integration`)."""

import httpx2 as httpx
import pytest

pytestmark = pytest.mark.integration


async def test_ready_with_real_dependencies(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/v1/ready")
    body = r.json()
    assert r.status_code == 200, body
    assert body["database"]["detail"] == "connected, pgvector installed"
    assert body["redis"]["ok"] is True
