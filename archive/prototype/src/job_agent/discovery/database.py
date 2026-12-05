
import json
import sqlite3

from pathlib import Path
from datetime import datetime, timezone

from job_agent.discovery.models import Job
from job_agent.discovery.deduplication import generate_job_hash


PROJECT_ROOT = Path(__file__).resolve().parents[3]

DATABASE_PATH = PROJECT_ROOT / "data" / "jobs" / "jobs.db"


def get_connection():
    """
    Create a connection to the SQLite database.
    """

    DATABASE_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    connection = sqlite3.connect(DATABASE_PATH)

    connection.row_factory = sqlite3.Row

    return connection


def initialize_database():
    """
    Create the jobs table if it does not exist.
    """

    with get_connection() as connection:

        connection.execute("""
            CREATE TABLE IF NOT EXISTS jobs (

                job_hash TEXT PRIMARY KEY,

                title TEXT NOT NULL,

                company TEXT NOT NULL,

                location TEXT,

                experience_level TEXT,

                source TEXT NOT NULL,

                job_url TEXT NOT NULL,

                discovered_at TEXT NOT NULL,

                job_data TEXT NOT NULL
            )
        """)

        connection.commit()


def save_jobs(jobs: list[Job]) -> int:
    """
    Save unique jobs into SQLite.

    Returns the number of newly inserted jobs.
    """

    initialize_database()

    inserted_count = 0

    with get_connection() as connection:

        for job in jobs:

            job_hash = generate_job_hash(job)

            job_data = json.dumps(
                job.model_dump(mode="json"),
                ensure_ascii=False
            )

            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO jobs (
                    job_hash,
                    title,
                    company,
                    location,
                    experience_level,
                    source,
                    job_url,
                    discovered_at,
                    job_data
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_hash,
                    job.title,
                    job.company,
                    job.location,
                    job.experience_level,
                    job.source,
                    str(job.job_url),
                    datetime.now(timezone.utc).isoformat(),
                    job_data,
                )
            )

            inserted_count += cursor.rowcount

        connection.commit()

    return inserted_count


def get_all_jobs() -> list[dict]:
    """
    Retrieve all stored jobs.
    """

    initialize_database()

    with get_connection() as connection:

        rows = connection.execute(
            "SELECT * FROM jobs ORDER BY discovered_at DESC"
        ).fetchall()

    return [
        dict(row)
        for row in rows
    ]
