"""API probes. Dependencies are pointed at closed ports, so /ready must report failure honestly."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APPLYP_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/none")
    monkeypatch.setenv("APPLYP_REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("APPLYP_LOG_JSON", "false")
    get_settings.cache_clear()
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    with TestClient(create_app(settings)) as c:
        yield c
    get_settings.cache_clear()


def test_health_is_ok(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "app": "ApplyP"}


def test_ready_reports_unreachable_dependencies(client: TestClient) -> None:
    r = client.get("/api/v1/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "not_ready"
    assert body["database"]["ok"] is False
    assert body["redis"]["ok"] is False


def test_request_id_is_echoed_or_generated(client: TestClient) -> None:
    r = client.get("/api/v1/health", headers={"X-Request-ID": "abc12345-req"})
    assert r.headers["X-Request-ID"] == "abc12345-req"
    generated = client.get("/api/v1/health").headers["X-Request-ID"]
    assert len(generated) == 36
