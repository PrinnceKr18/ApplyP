
import json
from pathlib import Path

from job_agent.discovery.models import Job


def load_jobs_from_json(file_path: str) -> list[Job]:
    """
    Load job listings from a JSON file
    and validate each listing using Pydantic.
    """

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"Job file not found: {path}")

    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, list):
        raise ValueError("Expected a JSON array of jobs.")

    jobs = []

    for item in data:
        job = Job.model_validate(item)
        jobs.append(job)

    return jobs
