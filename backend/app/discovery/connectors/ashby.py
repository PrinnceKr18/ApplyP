"""Ashby public Job Posting API (published for listing a company's open jobs)."""

from typing import Any, ClassVar

from app.discovery.connectors.base import (
    AccessMethod,
    ConfigError,
    FetchResult,
    board_token,
    company_config,
)
from app.discovery.http import NotFoundError, PoliteClient
from app.discovery.normalize import (
    EmploymentType,
    NormalizedJob,
    RemoteType,
    html_to_text,
    parse_iso,
    remote_type_from_text,
    sanitize_html,
)

API = "https://api.ashbyhq.com/posting-api/job-board"
_WORKPLACE: dict[str, RemoteType] = {"onsite": "onsite", "remote": "remote", "hybrid": "hybrid"}
_EMPLOYMENT: dict[str, EmploymentType] = {
    "fulltime": "full_time",
    "parttime": "part_time",
    "intern": "internship",
    "contract": "contract",
    "temporary": "temporary",
}


def normalize(raw: dict[str, Any], board: str, company: str | None) -> NormalizedJob:
    title = str(raw.get("title") or "").strip()
    url = raw.get("jobUrl")
    if not title or not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("posting has no title or URL")
    locations = [str(raw.get("location") or "")] + [
        str(s.get("location") or "")
        for s in raw.get("secondaryLocations") or []
        if isinstance(s, dict)
    ]
    locations = [loc for loc in dict.fromkeys(locations) if loc]
    workplace = str(raw.get("workplaceType") or "").lower()
    remote = _WORKPLACE.get(workplace) or (
        "remote" if raw.get("isRemote") is True else remote_type_from_text(*locations)
    )
    description_html = sanitize_html(raw.get("descriptionHtml"))
    apply = raw.get("applyUrl")
    return NormalizedJob(
        connector="ashby",
        source_job_id=str(raw["id"]),
        company_name=company or board,
        title=title,
        source_url=url,
        apply_url=apply if isinstance(apply, str) and apply.startswith("https://") else url,
        location_raw=", ".join(locations),
        locations=locations,
        remote_type=remote,
        employment_type=_EMPLOYMENT.get(str(raw.get("employmentType") or "").lower(), "unknown"),
        description_html=description_html,
        description_text=str(raw.get("descriptionPlain") or "") or html_to_text(description_html),
        posted_at=parse_iso(raw.get("publishedAt")),
        raw={k: raw.get(k) for k in ("id", "department", "team", "employmentType")},
    )


class AshbyConnector:
    name: ClassVar[str] = "ashby"
    label: ClassVar[str] = "Ashby board"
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
        return f"ashby:{config['board'].lower()}"

    async def _board(self, client: PoliteClient, board: str) -> list[dict[str, Any]]:
        data = await client.get_json(f"{API}/{board}")
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise ValueError("Ashby returned an unexpected response")
        return [j for j in jobs if isinstance(j, dict) and j.get("isListed", True) is not False]

    async def fetch(
        self, client: PoliteClient, config: dict[str, Any], company: str | None
    ) -> FetchResult:
        board = config["board"]
        result = FetchResult()
        for raw in await self._board(client, board):
            try:
                result.jobs.append(normalize(raw, board, company))
            except (KeyError, TypeError, ValueError):
                result.skipped += 1
        return result

    async def fetch_one(self, client: PoliteClient, board: str, job_id: str) -> NormalizedJob:
        # Ashby has no single-posting endpoint; find it on the board.
        for raw in await self._board(client, board):
            if str(raw.get("id")) == job_id:
                return normalize(raw, board, None)
        raise NotFoundError("This job is no longer listed on the company's Ashby board")
