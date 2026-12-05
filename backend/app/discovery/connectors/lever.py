"""Lever Postings API (public, published for listing a company's open jobs)."""

from datetime import UTC, datetime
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
    RemoteType,
    employment_type_from_text,
    html_to_text,
    remote_type_from_text,
    sanitize_html,
    split_locations,
)

HOSTS = {"global": "https://api.lever.co", "eu": "https://api.eu.lever.co"}
_WORKPLACE: dict[str, RemoteType] = {"onsite": "onsite", "remote": "remote", "hybrid": "hybrid"}


def _description(raw: dict[str, Any]) -> str:
    parts = [str(raw.get("description") or "")]
    for item in raw.get("lists") or []:
        if isinstance(item, dict):
            parts.append(f"<h4>{item.get('text') or ''}</h4><ul>{item.get('content') or ''}</ul>")
    parts.append(str(raw.get("additional") or ""))
    return "".join(parts)


def normalize(raw: dict[str, Any], site: str, company: str | None) -> NormalizedJob:
    title = str(raw.get("text") or "").strip()
    url = raw.get("hostedUrl")
    if not title or not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("posting has no title or URL")
    cats = raw.get("categories") or {}
    all_locations = [str(x) for x in cats.get("allLocations") or [] if x]
    location = ", ".join(all_locations) if all_locations else str(cats.get("location") or "")
    description_html = sanitize_html(_description(raw))
    created = raw.get("createdAt")
    workplace = str(raw.get("workplaceType") or "").lower()
    remote = _WORKPLACE.get(workplace) or remote_type_from_text(location)
    apply = raw.get("applyUrl")
    return NormalizedJob(
        connector="lever",
        source_job_id=str(raw["id"]),
        company_name=company or site,
        title=title,
        source_url=url,
        apply_url=apply if isinstance(apply, str) and apply.startswith("https://") else url,
        location_raw=location,
        locations=all_locations or split_locations(location),
        remote_type=remote,
        employment_type=employment_type_from_text(cats.get("commitment")),
        description_html=description_html,
        description_text=html_to_text(description_html),
        posted_at=(
            datetime.fromtimestamp(created / 1000, tz=UTC)
            if isinstance(created, int | float)
            else None
        ),
        raw={"id": raw.get("id"), "categories": cats, "country": raw.get("country")},
    )


class LeverConnector:
    name: ClassVar[str] = "lever"
    label: ClassVar[str] = "Lever site"
    access_method: ClassVar[AccessMethod] = "public_board_api"

    def validate_config(self, config: dict[str, Any]) -> dict[str, Any]:
        unknown = set(config) - {"site", "company", "region"}
        if unknown:
            raise ConfigError(f"Unknown settings: {', '.join(sorted(unknown))}")
        out: dict[str, Any] = {"site": board_token(config, "site")}
        region = config.get("region", "global")
        if region not in HOSTS:
            raise ConfigError("'region' must be 'global' or 'eu'")
        if region != "global":
            out["region"] = region
        if (company := company_config(config)) is not None:
            out["company"] = company
        return out

    def source_key(self, config: dict[str, Any]) -> str:
        return f"lever:{config['site'].lower()}"

    async def fetch(
        self, client: PoliteClient, config: dict[str, Any], company: str | None
    ) -> FetchResult:
        site = config["site"]
        host = HOSTS[config.get("region", "global")]
        data = await client.get_json(f"{host}/v0/postings/{site}", params={"mode": "json"})
        if not isinstance(data, list):
            raise ValueError("Lever returned an unexpected response")
        result = FetchResult()
        for raw in data:
            try:
                result.jobs.append(normalize(raw, site, company))
            except (KeyError, TypeError, ValueError):
                result.skipped += 1
        return result

    async def fetch_one(
        self, client: PoliteClient, site: str, posting_id: str, region: str = "global"
    ) -> NormalizedJob:
        raw = await client.get_json(
            f"{HOSTS[region]}/v0/postings/{site}/{posting_id}", params={"mode": "json"}
        )
        return normalize(raw, site, None)
