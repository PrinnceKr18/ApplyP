"""Synthetic API responses in the shape each job board returns. Companies are fictional."""

from typing import Any

GH_BOARD = "examplelabs"


def gh_job(
    job_id: int,
    title: str = "Machine Learning Engineer",
    location: str = "Bengaluru, India",
    content: str = "&lt;p&gt;Build ML systems. 0-2 years of experience.&lt;/p&gt;",
) -> dict[str, Any]:
    return {
        "id": job_id,
        "internal_job_id": job_id + 1,
        "title": title,
        "absolute_url": f"https://job-boards.greenhouse.io/{GH_BOARD}/jobs/{job_id}?gh_src=abc",
        "location": {"name": location},
        "updated_at": "2026-11-20T10:00:00-04:00",
        "first_published": "2026-11-18T10:00:00-04:00",
        "content": content,
        "company_name": "Example Labs",
        "metadata": [],
    }


def gh_board(*jobs: dict[str, Any]) -> dict[str, Any]:
    return {"jobs": list(jobs), "meta": {"total": len(jobs)}}


LEVER_SITE = "examplepay"


def lever_job(
    posting_id: str = "0b4f5a61-1111-4222-8333-944455556666",
    title: str = "Backend Engineer Intern",
    location: str = "Pune",
) -> dict[str, Any]:
    return {
        "id": posting_id,
        "text": title,
        "hostedUrl": f"https://jobs.lever.co/{LEVER_SITE}/{posting_id}",
        "applyUrl": f"https://jobs.lever.co/{LEVER_SITE}/{posting_id}/apply",
        "categories": {"commitment": "Intern", "location": location, "allLocations": [location]},
        "createdAt": 1795000000000,
        "workplaceType": "hybrid",
        "country": "IN",
        "description": "<div>Work on payments APIs in Python.</div>",
        "lists": [{"text": "Requirements", "content": "<li>Python</li><li>SQL</li>"}],
        "additional": "<div>Freshers welcome.</div>",
    }


ASHBY_BOARD = "exampleai"


def ashby_job(job_id: str = "9a8b7c6d-1111-4222-8333-944455556666") -> dict[str, Any]:
    return {
        "id": job_id,
        "title": "Applied AI Engineer",
        "employmentType": "FullTime",
        "location": "Bengaluru",
        "secondaryLocations": [{"location": "Remote - India"}],
        "publishedAt": "2026-11-25T08:00:00.000+00:00",
        "isListed": True,
        "isRemote": False,
        "workplaceType": "OnSite",
        "jobUrl": f"https://jobs.ashbyhq.com/{ASHBY_BOARD}/{job_id}",
        "applyUrl": f"https://jobs.ashbyhq.com/{ASHBY_BOARD}/{job_id}/application",
        "descriptionHtml": "<p>Ship LLM features.</p><script>alert(1)</script>",
        "descriptionPlain": "Ship LLM features.",
    }


def adzuna_job(job_id: int = 4242) -> dict[str, Any]:
    return {
        "id": str(job_id),
        "title": "<strong>Data Analyst</strong>",
        "company": {"display_name": "Example Analytics Pvt Ltd"},
        "location": {"display_name": "Hyderabad, Telangana"},
        "description": "Analyse data with SQL and Python. 1-3 years experience…",
        "redirect_url": f"https://www.adzuna.in/land/ad/{job_id}",
        "created": "2026-11-28T06:00:00Z",
        "contract_time": "full_time",
        "category": {"label": "IT Jobs"},
    }
