"""Adzuna official search API (India). Needs ADZUNA_APP_ID and ADZUNA_APP_KEY.

Adzuna returns a snippet of each description, not the full text, and links to its own
redirect page; ApplyP stores what Adzuna returns and labels it as such.
"""

from typing import Any, ClassVar

from app.core.config import get_settings
from app.discovery.connectors.base import (
    AccessMethod,
    ConfigError,
    ConnectorUnavailableError,
    FetchResult,
)
from app.discovery.http import PoliteClient
from app.discovery.normalize import (
    EmploymentType,
    NormalizedJob,
    html_to_text,
    parse_iso,
    remote_type_from_text,
    split_locations,
)

API = "https://api.adzuna.com/v1/api/jobs/in/search"
PAGE_SIZE = 50
MAX_PAGES = 5


def _employment(raw: dict[str, Any]) -> EmploymentType:
    if raw.get("contract_type") == "contract":
        return "contract"
    time = raw.get("contract_time")
    if time == "part_time":
        return "part_time"
    if time == "full_time" or raw.get("contract_type") == "permanent":
        return "full_time"
    return "unknown"


def normalize(raw: dict[str, Any]) -> NormalizedJob:
    title = html_to_text(str(raw.get("title") or ""))
    url = raw.get("redirect_url")
    company = str((raw.get("company") or {}).get("display_name") or "").strip()
    if not title or not company or not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("posting has no title, company or URL")
    location = str((raw.get("location") or {}).get("display_name") or "")
    text = html_to_text(str(raw.get("description") or ""))
    return NormalizedJob(
        connector="adzuna",
        source_job_id=str(raw["id"]),
        company_name=company,
        title=title,
        source_url=url,
        apply_url=url,
        location_raw=location,
        locations=split_locations(location),
        remote_type=remote_type_from_text(title, location),
        employment_type=_employment(raw),
        description_html=None,
        description_text=text,
        posted_at=parse_iso(raw.get("created")),
        raw={"id": raw.get("id"), "category": (raw.get("category") or {}).get("label")},
    )


class AdzunaConnector:
    name: ClassVar[str] = "adzuna"
    label: ClassVar[str] = "Adzuna search (India)"
    access_method: ClassVar[AccessMethod] = "official_api"

    def validate_config(self, config: dict[str, Any]) -> dict[str, Any]:
        unknown = set(config) - {"what", "where", "max_pages", "max_days_old"}
        if unknown:
            raise ConfigError(f"Unknown settings: {', '.join(sorted(unknown))}")
        what = " ".join(str(config.get("what", "")).split())
        if not 1 <= len(what) <= 200:
            raise ConfigError("'what' (the search keywords) is required")
        out: dict[str, Any] = {"what": what}
        where = " ".join(str(config.get("where", "")).split())
        if where:
            out["where"] = where[:100]
        pages = config.get("max_pages", 2)
        days = config.get("max_days_old", 30)
        if not isinstance(pages, int) or not 1 <= pages <= MAX_PAGES:
            raise ConfigError(f"'max_pages' must be 1-{MAX_PAGES}")
        if not isinstance(days, int) or not 1 <= days <= 90:
            raise ConfigError("'max_days_old' must be 1-90")
        out["max_pages"], out["max_days_old"] = pages, days
        return out

    def source_key(self, config: dict[str, Any]) -> str:
        return f"adzuna:{config['what'].lower()}|{config.get('where', '').lower()}"

    async def fetch(
        self, client: PoliteClient, config: dict[str, Any], company: str | None
    ) -> FetchResult:
        s = get_settings()
        if not s.adzuna_app_id or not s.adzuna_app_key:
            raise ConnectorUnavailableError(
                "Adzuna is not configured (set ADZUNA_APP_ID and ADZUNA_APP_KEY)"
            )
        result = FetchResult()
        for page in range(1, config["max_pages"] + 1):
            params: dict[str, Any] = {
                "app_id": s.adzuna_app_id,
                "app_key": s.adzuna_app_key.get_secret_value(),
                "what": config["what"],
                "results_per_page": PAGE_SIZE,
                "max_days_old": config["max_days_old"],
                "content-type": "application/json",
            }
            if config.get("where"):
                params["where"] = config["where"]
            data = await client.get_json(f"{API}/{page}", params=params)
            rows = data.get("results") or []
            for raw in rows:
                try:
                    result.jobs.append(normalize(raw))
                except (KeyError, TypeError, ValueError):
                    result.skipped += 1
            if len(rows) < PAGE_SIZE:
                break
        return result
