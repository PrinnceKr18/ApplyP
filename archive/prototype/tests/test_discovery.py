from job_agent.discovery.deduplication import remove_duplicates
from job_agent.discovery.models import Job
from job_agent.discovery.filters import filter_jobs



def test_filter_jobs():
    jobs = [
        Job(
            title="AI Engineer",
            company="Company A",
            location="Bengaluru, India",
            experience_level="Fresher",
            source="Test",
            job_url="https://example.com/job1",
        ),
        Job(
            title="Senior AI Engineer",
            company="Company B",
            location="Bengaluru, India",
            experience_level="5 years",
            source="Test",
            job_url="https://example.com/job2",
        ),
        Job(
            title="Machine Learning Engineer",
            company="Company C",
            location="Pune, India",
            experience_level="Entry-level",
            source="Test",
            job_url="https://example.com/job3",
        ),
    ]

    result = filter_jobs(jobs)

    assert len(result) == 2
    assert result[0].company == "Company A"
    assert result[1].company == "Company C"



def test_remove_duplicate_jobs():
    jobs = [
        Job(
            title="AI Engineer",
            company="Google",
            location="Bengaluru, India",
            source="Career Page",
            job_url="https://example.com/job1",
        ),
        Job(
            title="ai engineer",
            company="google",
            location="bengaluru, india",
            source="Job Feed",
            job_url="https://example.com/job2",
        ),
        Job(
            title="Data Science Engineer",
            company="Google",
            location="Bengaluru, India",
            source="Career Page",
            job_url="https://example.com/job3",
        ),
    ]

    result = remove_duplicates(jobs)

    assert len(result) == 2

from job_agent.discovery.collector import load_jobs_from_json


def test_load_jobs_from_json():
    jobs = load_jobs_from_json("data/jobs/sample_jobs.json")

    assert len(jobs) == 2
    assert jobs[0].title == "AI Engineer"
    assert jobs[1].company == "Example Tech"



from job_agent.discovery.greenhouse import normalize_greenhouse_job


def test_normalize_greenhouse_job():
    raw_job = {
        "id": 123,
        "title": "AI Engineer",
        "location": {
            "name": "Bengaluru, India"
        },
        "absolute_url": "https://example.com/jobs/123",
        "content": "Build AI applications using Python."
    }

    job = normalize_greenhouse_job(
        raw_job,
        "Example AI Company"
    )

    assert job.title == "AI Engineer"
    assert job.company == "Example AI Company"
    assert job.location == "Bengaluru, India"
    assert job.source == "Greenhouse"


from job_agent.discovery.lever import normalize_lever_job

from job_agent.discovery.database import (
    initialize_database,
    save_jobs,
    get_all_jobs,
)


def test_save_and_retrieve_jobs(tmp_path, monkeypatch):

    from job_agent.discovery import database

    # Use a temporary database for testing.
    test_database = tmp_path / "test_jobs.db"

    monkeypatch.setattr(
        database,
        "DATABASE_PATH",
        test_database
    )

    jobs = [
        Job(
            title="AI Engineer",
            company="Example Company",
            location="Bengaluru, India",
            experience_level="Fresher",
            source="Test",
            job_url="https://example.com/ai-engineer",
        )
    ]

    initialize_database()

    # First insertion should succeed.
    inserted = save_jobs(jobs)

    assert inserted == 1

    # Repeated insertion should be ignored.
    inserted_again = save_jobs(jobs)

    assert inserted_again == 0

    # Retrieve stored jobs.
    stored_jobs = get_all_jobs()

    assert len(stored_jobs) == 1
    assert stored_jobs[0]["title"] == "AI Engineer"
