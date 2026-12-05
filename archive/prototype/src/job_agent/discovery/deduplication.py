
import hashlib

from job_agent.discovery.models import Job


def generate_job_hash(job: Job) -> str:
    """
    Generate a unique fingerprint for a job listing.
    """

    unique_string = (
        f"{job.title.strip().lower()}|"
        f"{job.company.strip().lower()}|"
        f"{job.location.strip().lower()}"
    )

    return hashlib.sha256(
        unique_string.encode("utf-8")
    ).hexdigest()


def remove_duplicates(jobs: list[Job]) -> list[Job]:
    """
    Remove duplicate jobs using their generated hashes.
    """

    unique_jobs = []
    seen_hashes = set()

    for job in jobs:
        job_hash = generate_job_hash(job)

        if job_hash not in seen_hashes:
            seen_hashes.add(job_hash)
            unique_jobs.append(job)

    return unique_jobs
