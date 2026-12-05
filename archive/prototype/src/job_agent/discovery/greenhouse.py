
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from job_agent.discovery.models import Job


GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards"


def normalize_greenhouse_job(
    raw_job: dict,
    company_name: str,
) -> Job:
    """
    Convert a Greenhouse job response into our standard Job model.
    """

    location = raw_job.get("location") or {}

    return Job(
        title=raw_job["title"],
        company=company_name,
        location=location.get("name") or "Unknown",
        description=raw_job.get("content") or "",
        required_skills=[],
        source="Greenhouse",
        job_url=raw_job["absolute_url"],
        is_fresher_friendly=False,
    )


def fetch_greenhouse_jobs(
    board_token: str,
    company_name: str,
) -> list[Job]:
    """
    Fetch published jobs from a company's public Greenhouse board.
    """

    token = quote(board_token.strip(), safe="")

    url = f"{GREENHOUSE_API}/{token}/jobs?content=true"

    request = Request(
        url,
        headers={"User-Agent": "AIJobApplicationAgent/1.0"},
    )

    try:
        with urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))

    except HTTPError as error:
        raise RuntimeError(
            f"Greenhouse API returned HTTP {error.code}"
        ) from error

    except URLError as error:
        raise RuntimeError(
            f"Could not connect to Greenhouse: {error.reason}"
        ) from error

    jobs = []

    for raw_job in data.get("jobs", []):
        try:
            job = normalize_greenhouse_job(raw_job, company_name)
            jobs.append(job)

        except (KeyError, ValueError, TypeError) as error:
            print(
                f"Skipping invalid Greenhouse job: {error}"
            )

    return jobs
