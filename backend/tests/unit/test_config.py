import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_production_requires_secrets() -> None:
    with pytest.raises(ValidationError, match="encryption_key"):
        Settings(environment="production", _env_file=None)  # type: ignore[call-arg]


def test_production_accepts_configured_secrets() -> None:
    s = Settings(
        environment="production",
        encryption_key="enc-key-sentinel",  # type: ignore[arg-type]
        session_secret="session-secret-sentinel",  # type: ignore[arg-type]
        _env_file=None,  # type: ignore[call-arg]
    )
    assert s.environment == "production"
    # Secrets never appear in reprs (and so never in logs).
    assert "enc-key-sentinel" not in repr(s)
    assert "session-secret-sentinel" not in repr(s)


def test_default_llm_is_anthropic() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.llm_provider == "anthropic"
    assert s.llm_model == "claude-opus-5-5"
