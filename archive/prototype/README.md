# AI Job Application Agent

A human-reviewed AI assistant to discover suitable entry-level jobs in India, analyse job descriptions, prepare truthful application materials, and track applications.

**Approval policy:** Every application requires your review and explicit approval before submission. Phase 1 only creates and validates your candidate profile; it does not search or apply for jobs.

## Phase 1 scope
- Structured candidate profile using Pydantic.
- Local JSON storage.
- Profile validation and command-line display.
- Private profile data excluded from Git.

## Structure
```text
ai-job-application-agent/
├── data/
│   └── candidate_profile.example.json
├── src/job_agent/
│   ├── __init__.py
│   └── profile/
│       ├── __init__.py
│       ├── schema.py
│       ├── storage.py
│       └── cli.py
├── tests/test_profile.py
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## Setup (Windows PowerShell)
Use Python 3.10 or newer. Python 3.12 is a good choice.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

If PowerShell blocks activation:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## Create and use your profile
```powershell
python -m job_agent.profile.cli init
```
Edit `data/candidate_profile.json`, then run:
```powershell
python -m job_agent.profile.cli validate
python -m job_agent.profile.cli show
pytest
```

The `init` command does not overwrite an existing profile.

## Profile sections
- Personal/contact details
- Education
- Skills
- Projects and evidence
- Work experience
- Target roles, locations and experience level
- Job-source preferences
- Mandatory review-before-submission policy

Do not store passwords, OTPs, API keys, government identity numbers or other secrets in the profile. Do not commit your real profile JSON to GitHub.

## Later phases
1. Job discovery from permitted sources.
2. Job-description extraction and matching.
3. Tailored resume and cover-letter generation.
4. Browser-assisted form filling.
5. Explicit human approval and submission.
6. Application tracking and reminders.

Some job platforms restrict automated collection or applications. We will use permitted APIs and workflows, respect platform rules, and leave CAPTCHA/login/other human-only steps to you.

## Current limitations
No LLM, job search, resume parsing, browser automation, or application submission is implemented in Phase 1. Those will be added incrementally and tested.
