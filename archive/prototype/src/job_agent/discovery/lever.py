
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from job_agent.discovery.models import Job


LEVER_API = "https://api.lever.co/v0/postings"


def normalize_lever_job(
    raw_job: dict,
    company_name: str,
) -> Job:
    """
    Convert a Lever API response into our standard Job model.
    """

    categories = raw_job.get("categories") or {}

    location = categories.get("location") or "Unknown"

    description = (
        raw_job.get("descriptionPlain")
        or raw_job.get("description")
        or ""
    )

    job_url = (
        raw_job.get("hostedUrl")
        or raw_job.get("applyUrl")
    )

    if not job_url:
        raise ValueError("Job does not contain an application URL")

    return Job(
        title=raw_job["text"],
        company=company_name,
        location=location,
        job_type=categories.get("commitment"),
        experience_level=None,
        description=description,
        required_skills=[],
        source="Lever",
        job_url=job_url,
        is_fresher_friendly=False,
    )


def fetch_lever_jobs(
    site: str,
    company_name: str,
) -> list[Job]:
    """
    Fetch published job postings from a company's Lever site.
    """

    site_id = quote(site.strip(), safe="")

    url = f"{LEVER_API}/{site_id}?mode=json"

    request = Request(
        url,
        headers={
            "User-Agent": "AIJobApplicationAgent/1.0"
        },
    )

    try:
        with urlopen(request, timeout=20) as response:
            data = json.loads(
                response.read().decode("utf-8")
            )

    except HTTPError as error:
        raise RuntimeError(
            f"Lever API returned HTTP {error.code}"
        ) from error

    except URLError as error:
        raise RuntimeError(
            f"Could not connect to Lever: {error.reason}"
        ) from error

    if not isinstance(data, list):
        raise ValueError("Unexpected Lever API response format")

    jobs = []

    for raw_job in data:
        try:
            job = normalize_lever_job(
                raw_job,
                company_name,
            )
            jobs.append(job)

        except (KeyError, ValueError, TypeError) as error:
            print(f"Skipping invalid Lever job: {error}")

    return jobs
