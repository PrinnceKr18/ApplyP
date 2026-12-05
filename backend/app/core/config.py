"""Environment-based configuration. Secrets come only from env vars / .env, never from code."""

from functools import lru_cache
from typing import Literal

from pydantic import (
    AliasChoices,
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APPLYP_",
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ApplyP"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True

    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://applyp:applyp@localhost:5433/applyp")
    )
    redis_url: RedisDsn = Field(default=RedisDsn("redis://localhost:6379/0"))

    # Base64 32-byte key for AES-GCM field encryption. Required outside development/test.
    encryption_key: SecretStr | None = None
    # Secret used to sign session tokens. Required outside development/test.
    session_secret: SecretStr | None = None

    # LLM: Anthropic is the default provider; Groq is used when Anthropic is not configured or
    # rejects its credentials (see app/llm/gateway.py). Keys use their standard names.
    llm_provider: Literal["anthropic"] = "anthropic"
    llm_model: str = "claude-opus-5-5"
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("ANTHROPIC_API_KEY")
    )
    groq_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("GROQ_API_KEY")
    )
    groq_model: str = Field(
        default="openai/gpt-oss-20b",
        validation_alias=AliasChoices("APPLYP_GROQ_MODEL", "GROQ_MODEL"),
    )

    @field_validator("anthropic_api_key", "groq_api_key", mode="before")
    @classmethod
    def _blank_key_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Uploaded files (encrypted at rest). Local disk until object storage is wired in.
    storage_dir: str = "storage"
    max_upload_bytes: int = 5 * 1024 * 1024
    resume_parses_per_hour: int = 10

    # Login throttling: failures allowed per window before further attempts are refused.
    login_max_failures_per_email: int = 5
    login_max_failures_per_ip: int = 50
    login_failure_window_s: int = 15 * 60

    @property
    def secure_cookies(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def _require_secrets_in_production(self) -> "Settings":
        if self.environment == "production":
            missing = [
                name for name in ("encryption_key", "session_secret") if getattr(self, name) is None
            ]
            if missing:
                raise ValueError(f"Missing required production settings: {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
