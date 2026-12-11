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

    @field_validator(
        "anthropic_api_key", "groq_api_key", "adzuna_app_id", "adzuna_app_key", mode="before"
    )
    @classmethod
    def _blank_key_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Uploaded files (encrypted at rest). Local disk until object storage is wired in.
    storage_dir: str = "storage"
    max_upload_bytes: int = 5 * 1024 * 1024
    resume_parses_per_hour: int = 10

    # Job discovery. The User-Agent names ApplyP honestly; set a contact URL when hosting it.
    http_user_agent: str = "ApplyP/0.1 (job discovery; +https://github.com/PrinnceKr18/ApplyP)"
    http_timeout_s: float = 20.0
    discovery_interval_hours: float = 12.0
    job_sources_file: str | None = None  # default: config/job_sources.yaml
    job_imports_per_hour: int = 30

    # Matching (M4). Config files default to config/<name>.yaml in the repository.
    skills_taxonomy_file: str | None = None
    scoring_file: str | None = None
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: str = ".models"
    # Jobs scored per recommendation refresh, after a cheap pre-filter, and how many of them
    # may need an LLM requirement extraction (the rest use the taxonomy extractor).
    recommendation_candidates: int = 200
    llm_extractions_per_refresh: int = 25

    # Browser agent (M6). It may open only these hosts: in M6, only the mock application sites.
    browser_allowed_hosts: list[str] = ["mock-sites"]
    # Where the browser reaches the mock sites, and where the API reaches the live view.
    mock_sites_url: str = "http://mock-sites:8090"
    browser_live_url: str = "http://browser:6080"
    # A paused run (waiting for the user) closes its browser after this long.
    browser_idle_timeout_s: int = 30 * 60
    # How long an approval (its single-use submit token) stays valid.
    submit_token_ttl_s: int = 5 * 60
    browser_headless: bool = False  # headed on the container's virtual display
    # Adzuna's official API (has India coverage). Without both values the connector is off.
    adzuna_app_id: str | None = Field(default=None, validation_alias=AliasChoices("ADZUNA_APP_ID"))
    adzuna_app_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("ADZUNA_APP_KEY")
    )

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
