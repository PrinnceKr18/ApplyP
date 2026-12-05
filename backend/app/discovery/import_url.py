"""Recognising job links a user pastes in.

ApplyP reads a link only when it belongs to an ATS with a public job API. Sites whose terms
forbid automated access are never fetched: the user pastes the description instead.
"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

# Sites whose terms prohibit automated access to listings (checked 2026-12). Never fetched.
PROHIBITED_HOSTS = (
    "linkedin.com",
    "naukri.com",
    "indeed.com",
    "indeed.co.in",
    "wellfound.com",
    "angel.co",
    "glassdoor.com",
    "glassdoor.co.in",
    "foundit.in",
    "monsterindia.com",
    "instahyre.com",
    "internshala.com",
    "shine.com",
    "iimjobs.com",
    "hirist.tech",
    "cutshort.io",
)


class ImportUrlError(ValueError):
    """The link can't be imported. The message tells the user what to do instead."""


@dataclass(frozen=True)
class AtsRef:
    connector: str  # greenhouse | lever | ashby
    board: str
    job_id: str
    region: str = "global"


_UUID = r"[0-9a-fA-F-]{36}"
_BOARD = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def parse_job_url(url: str) -> AtsRef:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ImportUrlError("Enter a full link starting with https://")
    host = parts.hostname or ""
    path = parts.path

    for domain in PROHIBITED_HOSTS:
        if _host_matches(host, domain):
            raise ImportUrlError(
                f"{domain} does not allow automated access to its listings, so ApplyP won't "
                "open this link. Open the job yourself, copy the description, and paste it here."
            )

    # Greenhouse: boards.greenhouse.io/{board}/jobs/{id}, job-boards[.eu].greenhouse.io/...
    if _host_matches(host, "greenhouse.io"):
        m = re.match(rf"^/({_BOARD})/jobs/(\d+)", path)
        if m:
            return AtsRef("greenhouse", m.group(1), m.group(2))
        qs = parse_qs(parts.query)
        if "for" in qs and "token" in qs:  # embedded board links
            return AtsRef("greenhouse", qs["for"][0], qs["token"][0])
    # Lever: jobs.lever.co/{site}/{uuid}[/apply], jobs.eu.lever.co/...
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        m = re.match(rf"^/({_BOARD})/({_UUID})", path)
        if m:
            region = "eu" if host == "jobs.eu.lever.co" else "global"
            return AtsRef("lever", m.group(1), m.group(2).lower(), region)
    # Ashby: jobs.ashbyhq.com/{board}/{uuid}[/application]
    if host == "jobs.ashbyhq.com":
        m = re.match(rf"^/({_BOARD})/({_UUID})", path)
        if m:
            return AtsRef("ashby", m.group(1), m.group(2).lower())

    raise ImportUrlError(
        "ApplyP can read job links from Greenhouse, Lever and Ashby. For other sites, open the "
        "job, copy the description, and paste it here."
    )
