
from job_agent.discovery.greenhouse import fetch_greenhouse_jobs
from job_agent.discovery.lever import fetch_lever_jobs


# Add companies only after verifying their actual job-board identifiers.
GREENHOUSE_COMPANIES = [
    # {
    #     "name": "Company A",
    #     "board_token": "company-a",
    # },
]

LEVER_COMPANIES = [
    # {
    #     "name": "Company B",
    #     "site": "company-b",
    # },
]


def collect_from_greenhouse():
    all_jobs = []

    for company in GREENHOUSE_COMPANIES:
        try:
            jobs = fetch_greenhouse_jobs(
                board_token=company["board_token"],
                company_name=company["name"],
            )

            all_jobs.extend(jobs)

            print(
                f"Greenhouse | {company['name']}: "
                f"{len(jobs)} jobs"
            )

        except Exception as error:
            print(
                f"Greenhouse | {company['name']} failed: {error}"
            )

    return all_jobs


def collect_from_lever():
    all_jobs = []

    for company in LEVER_COMPANIES:
        try:
            jobs = fetch_lever_jobs(
                site=company["site"],
                company_name=company["name"],
            )

            all_jobs.extend(jobs)

            print(
                f"Lever | {company['name']}: "
                f"{len(jobs)} jobs"
            )

        except Exception as error:
            print(
                f"Lever | {company['name']} failed: {error}"
            )

    return all_jobs


def collect_all_jobs():
    """
    Collect jobs from every configured source.
    """

    greenhouse_jobs = collect_from_greenhouse()
    lever_jobs = collect_from_lever()

    all_jobs = greenhouse_jobs + lever_jobs

    print(f"Total jobs collected: {len(all_jobs)}")

    return all_jobs
