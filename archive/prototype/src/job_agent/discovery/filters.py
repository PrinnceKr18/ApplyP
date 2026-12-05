
from job_agent.discovery.models import Job


TARGET_ROLES = [
    "AI Engineer",
    "GenAI Engineer",
    "Agentic AI Engineer",
    "Data Science Engineer",
    "Machine Learning Engineer",
]

TARGET_LOCATION = "India"

ENTRY_LEVEL_KEYWORDS = [
    "fresher",
    "entry-level",
    "entry level",
    "junior",
    "graduate",
    "new grad",
    "0-1 years",
    "0 to 1 years",
    "0-2 years",
    "0 to 2 years",
]


def matches_role(job: Job) -> bool:
    title = job.title.lower()

    return any(
        role.lower() in title
        for role in TARGET_ROLES
    )


def matches_location(job: Job) -> bool:
    return TARGET_LOCATION.lower() in job.location.lower()


def matches_experience(job: Job) -> bool:
    if job.is_fresher_friendly:
        return True

    experience = (job.experience_level or "").lower()
    description = job.description.lower()

    return any(
        keyword in experience or keyword in description
        for keyword in ENTRY_LEVEL_KEYWORDS
    )


def filter_jobs(jobs: list[Job]) -> list[Job]:
    matching_jobs = []

    for job in jobs:
        if (
            matches_role(job)
            and matches_location(job)
            and matches_experience(job)
        ):
            matching_jobs.append(job)

    return matching_jobs
