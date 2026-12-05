"""The contract every job source implements."""

import re
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal, Protocol

from app.discovery.http import PoliteClient
from app.discovery.normalize import NormalizedJob

AccessMethod = Literal["official_api", "public_board_api", "user_import"]

BOARD_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class ConfigError(ValueError):
    """A source's configuration is invalid. The message is shown to the admin."""


class ConnectorUnavailableError(Exception):
    """The connector cannot run (e.g. its API key is not configured)."""


@dataclass
class FetchResult:
    jobs: list[NormalizedJob] = field(default_factory=list)
    # Postings that could not be normalized (missing title, bad URL...). Counted, not fatal.
    skipped: int = 0


class Connector(Protocol):
    name: ClassVar[str]
    access_method: ClassVar[AccessMethod]
    label: ClassVar[str]

    def validate_config(self, config: dict[str, Any]) -> dict[str, Any]:
        """Return the cleaned config, or raise ConfigError."""
        ...

    def source_key(self, config: dict[str, Any]) -> str: ...

    async def fetch(
        self, client: PoliteClient, config: dict[str, Any], company: str | None
    ) -> FetchResult: ...


def board_token(config: dict[str, Any], field_name: str = "board") -> str:
    value = str(config.get(field_name, "")).strip()
    if not BOARD_TOKEN.match(value):
        raise ConfigError(f"'{field_name}' must be the board's identifier, e.g. 'acme'")
    return value


def company_config(config: dict[str, Any]) -> str | None:
    value = config.get("company")
    if value is None:
        return None
    value = " ".join(str(value).split())
    if not 1 <= len(value) <= 200:
        raise ConfigError("'company' must be 1-200 characters")
    return value
