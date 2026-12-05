"""Greenhouse Job Board API (public, published for listing a company's open jobs)."""

from typing import Any, ClassVar

from app.discovery.connectors.base import (
    AccessMethod,
    ConfigError,
    FetchResult,
    board_token,
    company_config,
)
from app.discovery.http import PoliteClient
from app.discovery.normalize import (
    NormalizedJob,
    employment_type_from_text,
    html_to_text,
    parse_iso,
    remote_type_from_text,
    sanitize_html,
    split_locations,
)

API = "https://boards-api.greenhouse.io/v1/boards"


def normalize(raw: dict[str, Any], board: str, company: str | None) -> NormalizedJob:
    title = str(raw.get("title") or "").strip()
    url = raw.get("absolute_url")
    if not title or not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("posting has no title or URL")
    location = str((raw.get("location") or {}).get("name") or "")
    description_html = sanitize_html(raw.get("content"), escaped=True)
    meta = " ".join(
        str(m.get("value") or "")
        for m in raw.get("metadata") or []
        if isinstance(m, dict) and "type" in str(m.get("name", "")).lower()
    )
    employment = employment_type_from_text(meta)
    if employment == "unknown":
        employment = employment_type_from_text(title) if "intern" in title.lower() else "unknown"
    return NormalizedJob(
        connector="greenhouse",
        source_job_id=str(raw["id"]),
        company_name=company or str(raw.get("company_name") or board),
        title=title,
        source_url=url,
        apply_url=url,
        location_raw=location,
        locations=split_locations(location),
        remote_type=remote_type_from_text(location, title),
        employment_type=employment,
        description_html=description_html,
        description_text=html_to_text(description_html),
        posted_at=parse_iso(raw.get("first_published")) or parse_iso(raw.get("updated_at")),
        raw={k: raw.get(k) for k in ("id", "internal_job_id", "requisition_id", "updated_at")},
    )


class GreenhouseConnector:
    name: ClassVar[str] = "greenhouse"
    label: ClassVar[str] = "Greenhouse board"
    access_method: ClassVar[AccessMethod] = "public_board_api"

    def validate_config(self, config: dict[str, Any]) -> dict[str, Any]:
        unknown = set(config) - {"board", "company"}
        if unknown:
            raise ConfigError(f"Unknown settings: {', '.join(sorted(unknown))}")
        out: dict[str, Any] = {"board": board_token(config)}
        if (company := company_config(config)) is not None:
            out["company"] = company
        return out

    def source_key(self, config: dict[str, Any]) -> str:
        return f"greenhouse:{config['board'].lower()}"

    async def fetch(
        self, client: PoliteClient, config: dict[str, Any], company: str | None
    ) -> FetchResult:
        board = config["board"]
        data = await client.get_json(f"{API}/{board}/jobs", params={"content": "true"})
        result = FetchResult()
        for raw in data.get("jobs") or []:
            try:
                result.jobs.append(normalize(raw, board, company))
            except (KeyError, TypeError, ValueError):
                result.skipped += 1
        return result

    async def fetch_one(self, client: PoliteClient, board: str, job_id: str) -> NormalizedJob:
        raw = await client.get_json(f"{API}/{board}/jobs/{job_id}")
        return normalize(raw, board, None)
