
import json
from pathlib import Path
from job_agent.discovery.sources import collect_all_jobs
from job_agent.discovery.collector import load_jobs_from_json
from job_agent.discovery.filters import filter_jobs
from job_agent.discovery.deduplication import remove_duplicates
from job_agent.discovery.database import save_jobs

# Locate the project root directory.
PROJECT_ROOT = Path(__file__).resolve().parents[3]

def run_pipeline(
    input_path: str | Path,
    output_path: str | Path,
):
    """
    Run the complete job discovery pipeline.
    """

    # Step 1: Collect jobs
   sample_jobs = load_jobs_from_json(str(input_path))
live_jobs = collect_all_jobs()

all_jobs = sample_jobs + live_jobs
    print(f"Jobs collected: {len(all_jobs)}")

    # Step 2: Filter relevant jobs
    matching_jobs = filter_jobs(all_jobs)
    print(f"Jobs after filtering: {len(matching_jobs)}")

    # Step 3: Remove duplicate jobs
    unique_jobs = remove_duplicates(matching_jobs)
    print(f"Jobs after removing duplicates: {len(unique_jobs)}")

    inserted_count = save_jobs(unique_jobs)

    print(f"New jobs saved to database: {inserted_count}")

    # Step 4: Save matching jobs
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    job_data = [
        job.model_dump(mode="json")
        for job in unique_jobs
    ]

    output_file.write_text(
        json.dumps(job_data, indent=4, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"Matching jobs saved to: {output_file.resolve()}")

    return unique_jobs

if __name__ == "__main__":
    input_file = PROJECT_ROOT / "data" / "jobs" / "sample_jobs.json"
    output_file = PROJECT_ROOT / "data" / "jobs" / "matched_jobs.json"

    run_pipeline(input_file, output_file)


