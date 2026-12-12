# ApplyP

A human-supervised AI job application agent. ApplyP discovers jobs, explains how well
each one fits you, prepares truthful tailored documents, fills application forms in a
browser, and **submits only after you approve that specific application**.

Architecture, schema, agent workflow and roadmap: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Status

| Milestone | State |
|---|---|
| M0 Foundation: repo layout, config, redacted logging, field encryption, health probes, Alembic baseline, Celery, Docker Compose, CI | **Implemented** |
| M1 Auth + profile + resume parsing | **In progress.** Done: accounts, login sessions with CSRF protection, login throttling, hash-chained audit log, per-user encryption keys, profile save/load with revisions, citable profile facts, resume upload (PDF/DOCX, encrypted at rest) and AI parsing with a check that every value appears in the resume. Not yet: gap analysis, email verification, scanned-PDF (OCR) support |
| M2 Frontend shell | **Implemented.** Next.js dashboard: sign in / create account, dashboard with profile completeness and uploaded files, full profile editor with save conflict handling, resume upload, and draft review that highlights values not found in the resume and requires each to be fixed or confirmed. Sections for later milestones are shown disabled in the sidebar |
| M3 Job discovery | **Implemented.** Greenhouse, Lever and Ashby board connectors (public job APIs) and Adzuna (official API, needs a key); 13 India-hiring boards preconfigured in `config/job_sources.yaml`; robots.txt checks, per-host rate limits and backoff; deduplication by posting id and by company/title/location; jobs closed when a board stops listing them; scheduled runs every 12 h; search with filters (keywords, location incl. city aliases, work mode, job type, experience asked, posting date); job detail; importing Greenhouse/Lever/Ashby links or pasted job text (private to you); a Sources screen. Not yet: embedding-based near-duplicate matching (needs M4's embeddings), ETag caching, generic career-page reading |
| M4 Matching engine | **Implemented.** Each job's requirements are read by the LLM (checked against the description: anything it doesn't state is dropped) or, without an LLM, by keyword rules over a 130-skill taxonomy (`config/skills_taxonomy.yaml`); local embeddings (`BAAI/bge-small-en-v1.5`, run by the worker, nothing sent out); a deterministic, inspectable score from `config/scoring.yaml` (required/preferred skills, relevance of your projects and experience, experience, education, location) with eligibility caps; a **Matches** page that scores the open jobs nearest your profile; **Check my fit** on every job with the full breakdown, the facts behind each strength, and an optional AI explanation that can't change the score and is rejected if it cites numbers not in the data; skill gaps on the dashboard; an extraction eval in `evals/`. Not yet: partial credit for related skills, near-duplicate job merging |
| M5 Resume, cover letter and question answering | **Implemented.** **Tailor my resume** and **Write a cover letter** on any job: the AI chooses, orders and rewords your own profile lines, each citing the facts it states; a deterministic fact check rejects any line with a number, skill, name or degree its sources don't contain (regenerated once, then dropped and reported). Titles, organizations, dates and education are copied from your profile, never written by the AI. Without an AI provider the resume is your own lines reordered by relevance. **Resumes & Cover Letters** shows your profile and the tailored version side by side, the source of every line, and what was removed; documents download as PDF or Word only after you approve them. **Answer Bank**: form questions are classified; salary, notice period, work authorization, demographic and legal questions are never sent to the AI and are answered only from your saved answers (encrypted); other questions are drafted from your profile and fact-checked. An adversarial eval in `evals/documents/`. Not yet: the LangGraph prepare graph (moved to M6), editing a draft by hand |
| M6 Browser agent (mock sites) | **Implemented.** **Applications** → *Practice on a mock site* (six fictional forms in `mock-sites/`: Greenhouse-, Lever- and multi-step-style, an unlabelled "tricky" form, CAPTCHA and login walls). With an approved resume, **Let the agent fill the form**: a real Chromium in the `browser` container observes the form (labels, ARIA, legends, placeholders), maps each field to one of ~45 canonical keys (adapter rules, label rules, then an LLM limited to those keys), fills it by a fixed policy (profile; approved documents only; fact-checked AI drafts for open questions; salary, notice and relocation only from your answer bank; legal, visa, demographic and category questions and consent boxes never), reads every value back, moves through multi-step forms, and **stops before the final submit button**. It pauses (LangGraph interrupt) for CAPTCHAs, sign-in, one-time codes, or required questions only you can answer; you answer in the app or act in the **live browser view** (noVNC, proxied only to you), then resume. Activity streams live (SSE); every page's fields, sources and a screenshot are kept encrypted. The browser can open only the mock-sites host and has no way to click a submit button. Field-mapping eval in `evals/forms/` (100% on 70 fields). Not yet: real employers' sites, more than one run at a time per browser container |
| M7 Approval and submission | **Implemented.** When the agent stops before submit, the application page becomes the **review screen**: every field with its value and source, screenshots, the approved documents, and any required field still empty (which blocks approval). **Approve and submit** needs a tick on "I reviewed every field" and is bound to the SHA-256 fingerprint of exactly that form (every field, whether it is required, its value; uploads by content). The **SubmissionGuard** issues a single-use token that expires after 5 minutes (only its hash is stored). The browser then opens the form again, fills **only the values you approved**, recomputes the fingerprint and redeems the token (one atomic database update) for a one-time permit; the submit button can be pressed only with that permit. A changed value, a changed form, an expired or reused token, or a host other than the mock sites means nothing is sent and the application returns to review. Declaration and consent boxes are ticked only when you tick them in ApplyP. The confirmation page is kept (text and screenshot); every approval, permit, refusal and submission is in the audit log. **Don't submit** closes the application. Submitting works **only on the mock sites**, whose server records field names only. **Review & Submit** lists what waits for you. Not yet: real employers' sites, editing a single value on the review screen (fill again instead), automatic retry after a restart mid-submit |
| M8 Tracking, privacy and audit | **Implemented.** **Application Tracker**: every application (sent by ApplyP with your approval, or one you made yourself and recorded with **I applied myself** on a job), with search, filters, source, applied date and next reminder. After submitting you record what the employer does (under review, interview, offer, rejected) through the same state machine that guards everything else; ApplyP doesn't read email. Each application has a timeline (statuses, approvals, notes, reminders), private encrypted notes and follow-up reminders, shown in the app when due (no email or push notifications). Analytics: sent, response rate, interviews, offers, median days to hear back, a funnel, applications per week and by source. **Export CSV** (formula-safe). **Settings**: download all your data (a ZIP of JSON plus your uploads, after re-entering your password), delete your account (password and typing DELETE; rows and files removed), sign out everywhere. **Safety & Audit**: the guarantees, your audit log and a hash-chain integrity check. Not yet: email/push reminders, reading employer replies from your inbox, changing your password |
| M9 Production readiness | Planned |

Nothing listed as planned exists yet. The earlier prototype (profile CLI, Greenhouse and
Lever fetchers) is kept unchanged for reference in `archive/prototype/`; its parts are
ported milestone by milestone.

## Repository layout

```text
backend/        FastAPI app, Celery workers, Alembic migrations, tests
frontend/       Next.js dashboard
mock-sites/     Fictional application sites the browser agent practises on (M6)
evals/          Evaluation datasets and runners
infra/          Docker Compose and Dockerfiles
config/         Scoring weights, skills taxonomy, job sources
docs/           Architecture and runbooks
archive/        Original prototype, read-only
```

## Requirements

- Python 3.12
- Docker Desktop (for PostgreSQL + pgvector, Redis and MinIO)
- Node.js 20+ (from M2)

## Setup (Windows PowerShell)

```powershell
# 1. Configuration
Copy-Item .env.example .env
# Edit .env. For anything beyond local development set APPLYP_ENCRYPTION_KEY,
# APPLYP_SESSION_SECRET and new database/MinIO passwords.

# 2. Backend virtual environment
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 3. Unit tests (no services needed)
pytest
```

> Tip: this folder is inside OneDrive. Syncing a `.venv` with thousands of files makes
> installs slow; consider excluding `backend/.venv` from OneDrive sync.

## Run the stack

Start Docker Desktop first, then from the repository root:

```powershell
docker compose -f infra/docker-compose.yml --env-file .env up -d --build
```

This starts Postgres (pgvector, on host port 5433), Redis, runs `alembic upgrade head` once, then
starts the API on http://localhost:8000, a Celery worker, the `beat` scheduler, the browser agent
(`browser`, Chromium on a virtual display) with the fictional `mock-sites`, and the dashboard on
**http://localhost:3000**.

> If another app (for example another Next.js dev server) also uses port 3000, `localhost:3000`
> may open that app instead. Use **http://127.0.0.1:3000** for ApplyP, or stop the other app.

Check it:

```powershell
curl http://localhost:8000/api/v1/health   # process is up
curl http://localhost:8000/api/v1/ready    # 200 only if Postgres+pgvector and Redis are reachable
```

API docs (development only): http://localhost:8000/docs

### Run the API on the host instead (faster reload)

```powershell
docker compose -f infra/docker-compose.yml --env-file .env up -d postgres redis
cd backend
alembic upgrade head
uvicorn app.main:app --reload
celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=INFO   # separate terminal
```

(`--pool=solo` is needed because Celery's default pool does not run on Windows.)

### Job discovery

On startup the stack loads the sources in `config/job_sources.yaml` and the `beat` service
checks each enabled source right away, then every `APPLYP_DISCOVERY_INTERVAL_HOURS` (12).
The first check of all 13 boards takes a few minutes and finds about 2,000 jobs (about 500 in
India). Search them under **Job Discovery**.

Adding, switching off or re-checking sources needs an admin. Make your own account an admin
after signing up:

```powershell
docker compose -f infra/docker-compose.yml exec api python -m app.cli make-admin you@example.com
```

To add boards permanently, edit `config/job_sources.yaml` and restart the stack (or run
`python -m app.cli sync-sources`). Adzuna needs `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` in `.env`
(free at https://developer.adzuna.com); then switch its source on.

Which sites ApplyP reads, and how:

| Source | How | Notes |
|---|---|---|
| Greenhouse, Lever, Ashby boards | Their public job-board APIs | robots.txt checked, at most one request per host every 2 s (or the site's Crawl-delay) |
| Adzuna | Official API with your key | Adzuna shares a summary, not the full description |
| A Greenhouse/Lever/Ashby job link you paste | That board's API | Becomes a normal shared job |
| LinkedIn, Naukri, Indeed, Wellfound and similar | **Never opened.** Their terms forbid automated access | Paste the job text instead; pasted jobs are visible only to you |

### Matching

Open **Matches** and press **Refresh matches**. The worker embeds your profile, picks the open
jobs nearest to it that fit your location, work-mode and job-type preferences (up to
`APPLYP_RECOMMENDATION_CANDIDATES`, 200), reads their requirements and scores them. It takes from
a few seconds to several minutes: the first `APPLYP_LLM_EXTRACTIONS_PER_REFRESH` (25) jobs are
read by the LLM, and on Groq's free tier rate limits slow this down. After the first failed LLM
call the rest of that refresh uses the keyword rules. On any job page, **Check my fit** shows
the breakdown for that job.

The first time, the worker downloads the embedding model (about 130 MB) into the `models`
volume and embeds every open job (about 300 a minute on a laptop CPU).

How scores work, in short (all numbers in `config/scoring.yaml`):

- Score = fit × eligibility. Fit: required skills 35, preferred skills 10, role 15 (how much of
  one of your target roles the job title contains, seniority words ignored), relevance of your
  profile to the job text 20. Eligibility: experience 15, education 10, location 10. A part
  that can't be assessed is left out and the rest of its group rescaled, never counted as zero.
- A job that lists no skills is judged on its title and relevance; with no target roles in your
  profile its fit is at most 40, because embedding relevance alone is too weak a signal.
- Strong match at 70+, possible at 45+. Caps: a graduation year outside the stated range, or
  none of the required skills, means *Unlikely*; missing 2+ years of experience, a location
  outside your preferences (including remote jobs only open in other countries) or a job type
  you didn't select means at most *Possible*.
- Soft skills (communication, teamwork) are shown but not scored.
- Editing your profile marks stored matches out of date until you refresh.

Check requirement extraction quality with `python ../evals/requirements/run.py` from
`backend/` (add `--llm` to include the LLM extractor; it uses your API key).

### Resumes, cover letters and form questions

On a job's page, **Tailor my resume** or **Write a cover letter**. The worker writes it in the
background (cover letters need an AI provider; resumes fall back to your own lines, reordered
by relevance to the job). Then review it under **Resumes & Cover Letters**:

- Click any line to see the profile fact (or the exact job-posting text) it is based on.
- The **Fact check** card lists what was removed and why. A line is removed if it contains a
  number, skill, company, product, place, acronym or degree that its cited facts don't, or if
  it cites facts from a different job or project. The check is deliberately strict and can
  reject a fair rewording. It checks facts, not tone: a word like "scalable" or
  "production-ready" can get through, so read every line before approving.
- **Approve** when every line is accurate; then download PDF or Word. Your name and contact
  details are added only when the file is rendered; they are never sent to the AI. If you edit
  your profile so that a cited line disappears, the draft can't be approved; write a new version.

**Answer Bank** (also linked from each job page as *Form questions*): paste a question from an
application form. Salary/CTC, notice period, visa or work authorization, personal and
demographic, and legal or consent questions are never drafted: ApplyP shows your saved answer
for that question, or asks you to write one. Saved answers are encrypted with your key and
matched to new questions by wording (same category, 90% similar).

Check the fact check with `python ../evals/documents/run.py` from `backend/`: 25 fabricated
lines (inflated numbers, also in words or as "3x", added tools, invented employers, places,
awards and degrees, wrong entries, fake quotes) must be rejected and 10 faithful rewordings
accepted.

### Applications and the browser agent

**Applications** → *Practice on a mock site* adds a private, fictional job whose application
form is one of the mock sites, and opens its application. Tailor and approve a resume for it
(the agent uploads only approved documents), then **Let the agent fill the form**:

- The agent opens the form in Chromium in the `browser` container. While it works, the page
  shows the **live browser** (you can click and type in it) and the activity as it happens.
- It fills what it can source: contact details and education from your profile, your approved
  resume and cover letter, open questions drafted from your profile and fact-checked (when an
  AI provider is set), and salary, notice period, relocation and experience only from your
  **Answer Bank**. Work authorization, visa, legal, demographic and category questions and
  consent or declaration boxes are never answered by the agent.
- When a required question needs you, a CAPTCHA appears, or the site asks you to sign in, it
  pauses. Answer the questions it lists (used for this application only, stored encrypted),
  or act in the live view, then **Resume**. After 30 minutes idle it closes the browser.
- It stops at the final submit button and shows every field with its value and source, plus a
  screenshot. Nothing is submitted until you approve.
- **Review, then approve or decline.** Tick "I reviewed every field" and **Approve and submit**.
  Within 5 minutes the browser fills the form again with exactly the values you approved and
  submits it once, only if nothing changed. Otherwise nothing is sent and the form comes back for
  review. **Don't submit** closes the application. Submitted applications can't be deleted; they
  stay in your history with the site's confirmation page.

### Tracking applications

- **Application Tracker** lists what you applied to. Applied on your own? Open the job in Job
  Discovery and choose **I applied myself**: it is recorded (nothing is sent) and tracked the
  same way.
- On a sent application, record the employer's response: **Under review**, **Interview**,
  **Offer** or **Rejected** (offer and rejected are final). Add notes and reminders ("In 7
  days"); due reminders show on the dashboard and in the tracker.
- **Export CSV** downloads the tracker with its current filter. **Settings** → *Download all your
  data* gives a ZIP of everything ApplyP holds about you; *Delete your account* removes it.

The browser may open only the hosts in `APPLYP_BROWSER_ALLOWED_HOSTS` (the `mock-sites`
container); every other request is blocked. Applications for real jobs are refused.

Check field mapping on the mock forms (in the browser image, since Playwright's Chromium runs
in Docker):

```powershell
docker run --rm -v "${PWD}:/repo:ro" -w /repo/backend -e PYTHONPATH=/repo/backend --entrypoint python applyp-browser python ../evals/forms/run.py
```

### Run the dashboard on the host (hot reload)

With the API running on port 8000 (and the `web` container stopped, since both use port 3000):

```powershell
cd frontend
npm install
npm run dev          # http://localhost:3000
```

The dashboard calls `/api/v1/...` on its own origin and Next.js forwards those requests to
`APPLYP_API_ORIGIN` (default `http://localhost:8000`), so session cookies stay first-party. After
changing the API, regenerate the TypeScript types with `npm run gen:api` (API must be running).

### Integration tests

With Postgres and Redis running:

```powershell
cd backend
pytest -m integration
```

The tests create and migrate their own database (`applyp_test`) and use Redis database 15, so
they never touch your development data. The browser agent tests (`test_browser_agent.py`) need
Playwright's Chromium and skip without it; run them in the browser image on the stack's network:

```powershell
docker compose -f infra/docker-compose.yml run --rm --no-deps --user root -v "${PWD}:/repo:ro" -w /repo/backend -e PYTHONPATH=/repo/backend --entrypoint sh browser -c "pip install -q pytest pytest-asyncio httpx2 && python -m pytest -p no:cacheprovider -m integration tests/integration/test_browser_agent.py"
```

## API overview (implemented so far)

All under `/api/v1`. Writes need the `X-CSRF-Token` header returned at sign-in.

| Endpoint | Purpose |
|---|---|
| `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | Accounts and sessions |
| `GET /profile`, `PUT /profile`, `GET /profile/facts` | Profile, with revision checks |
| `POST /documents/resume` (multipart `file`) | Upload a PDF/DOCX resume; parsing runs in the background |
| `GET /profile/drafts/{id}` | Parsed draft: status, profile, and values not found in the resume |
| `POST /profile/drafts/{id}/confirm` | Save the reviewed draft. Values not found in the resume must each be accepted explicitly |
| `GET /documents` | Your uploaded files |
| `GET /jobs?q=&location=&remote=&employment=&posted_within_days=&max_experience_years=&page=` | Search jobs |
| `GET /jobs/{id}` | Job detail with sanitized description and where it was found |
| `POST /jobs/import` `{url}` or `{title, company, location, description, apply_url?}` | Import a job (30 per hour) |
| `GET /sources`, `GET /connectors`, `GET /discovery/runs` | Sources and recent runs |
| `POST /sources`, `PATCH /sources/{id}`, `POST /sources/{id}/runs` | Admin only: add, edit, check now |
| `GET /jobs/{id}/match?explain=` | Your fit for a job: score, breakdown, requirements, explanation (`explain=true`: AI explanation, 30 per hour) |
| `GET /recommendations?page=&include_poor=`, `POST /recommendations/refresh` | Your scored matches; start a background refresh (6 per hour) |
| `GET /profile/gaps` | Skills your best matches ask for that your profile doesn't show |
| `POST /jobs/{id}/documents` `{kind: resume\|cover_letter}` | Write a tailored document in the background (20 per hour) |
| `GET /generated-documents?job_id=`, `GET /generated-documents/{id}` | Your documents; one with its content, the original, citations and the fact-check report |
| `POST /generated-documents/{id}/approve`, `DELETE /generated-documents/{id}` | Approve a draft; delete |
| `GET /generated-documents/{id}/file?format=pdf\|docx` | Download an approved document |
| `POST /questions/answer` `{question, job_id?}` | Suggest an answer to a form question (60 per hour) |
| `GET /answers`, `POST /answers`, `PUT /answers/{id}`, `DELETE /answers/{id}` | Your answer bank |
| `GET /applications/mock-jobs`, `POST /applications/practice` `{mock_id}` | Fictional practice jobs; start one |
| `POST /applications` `{job_id}`, `GET /applications`, `GET /applications/{id}`, `DELETE /applications/{id}` | Applications (only mock-site jobs can be filled) |
| `POST /applications/{id}/fill` | Start the browser agent (30 per hour); it stops before submitting |
| `POST /applications/{id}/approve` `{payload_hash, confirm: true}` | Approve the reviewed form for one submission (20 per hour); the browser submits it if it still matches |
| `POST /applications/{id}/reject` | Don't submit; closes the application |
| `POST /applications/{id}/answers` `{answers[], resume}`, `POST /applications/{id}/resume`, `POST /applications/{id}/cancel` | Answer what the agent asked, resume, or stop it |
| `GET /applications/{id}/events?after=`, `GET /applications/{id}/events/stream` | Activity; live as server-sent events |
| `GET /applications/{id}/steps/{n}/screenshot` | Screenshot of a filled page (or the page after submitting) |
| `GET /applications/{id}/live/vnc_lite.html`, WebSocket `/applications/{id}/live/websockify` | Live browser view, only for you and only while the agent works |
| `GET /tracker?state=&q=&sent=`, `GET /tracker/analytics`, `GET /tracker/export.csv` | The tracker, its numbers, and the CSV |
| `POST /applications/{id}/status` `{state, note}`, `POST /applications/mark-applied` `{job_id, applied_at}` | Record the employer's response; track an application you made yourself |
| `GET /applications/{id}/timeline`, `GET\|POST /applications/{id}/notes`, `DELETE /notes/{id}` | Timeline and notes |
| `GET /reminders?open=&within_days=`, `GET\|POST /applications/{id}/reminders`, `PATCH\|DELETE /reminders/{id}` | Reminders |
| `POST /me/export` `{password}`, `POST /me/delete` `{password, confirm: "DELETE"}`, `POST /me/sign-out-everywhere` | Your data and sessions (5 wrong passwords an hour, then wait) |
| `GET /audit?before=&limit=`, `POST /audit/verify` | Your audit entries; check the whole log's hash chain |
| `GET /health`, `GET /ready` | Probes |

Interactive docs: http://localhost:8000/docs (development only).

## LLM providers

ApplyP calls an LLM through `backend/app/llm/gateway.py`:

1. **Anthropic** (`claude-opus-5-5`) when `ANTHROPIC_API_KEY` is set.
2. **Groq** (`GROQ_MODEL`, default `openai/gpt-oss-20b`) when Anthropic is not configured or
   rejects its key.

It only falls back when a provider is unavailable. A refusal or invalid output is reported as
an error, never silently retried on another provider. Every call must return JSON that
validates against a Pydantic model.

Note that resume and job text sent for analysis goes to whichever provider serves the call.
Matching, tailoring, cover letters and question answers never send your name or contact
details: the AI gets only your profile facts (summary, skills, projects, experience,
achievements) and the job posting, which is marked as untrusted content.

## Quality checks

```powershell
cd backend
ruff check .
ruff format --check .
mypy app
pytest

cd ../frontend
npm run typecheck
npm run build
```

## Safety guarantees (enforced in code as they are built)

- The application policy is `review_required` and cannot be changed through the API.
- Submissions need your explicit approval of that exact form: a single-use, 5-minute token
  bound to the form's fingerprint, of which only a hash is stored, redeemed atomically for a
  one-time permit that the submit click requires (implemented: `backend/app/services/submission.py`,
  `backend/app/browser/permit.py`). Tested in `backend/tests/integration/test_approval_compliance.py`
  and `test_browser_submit.py`.
- CAPTCHA, MFA and login walls pause the agent for you; they are never bypassed
  (implemented: `backend/app/browser/blockers.py`).
- The browser agent can't click a submit button without that permit (it can fill fields and
  press a "next" button that isn't a submit), never ticks a declaration or consent box you didn't
  tick, and can open only the mock sites (implemented: `backend/app/browser/actions.py`).
- Logs pass through a redaction filter that removes emails, phone numbers, tokens and
  sensitive fields (implemented: `backend/app/core/redaction.py`).
- Sensitive columns are encrypted with AES-256-GCM bound to their row
  (implemented: `backend/app/core/crypto.py`; wired to tables from M1; notes and reminder titles
  from M8).
- Only the approved submit path can mark an application submitted by the agent; the other way in
  is you recording an application you made yourself (implemented:
  `backend/app/services/applications.py`, `transition`).
- You can export or delete all your data; both ask for your password again (implemented:
  `backend/app/services/account.py`). The audit log is append-only, so a deleted account's entries
  stay, holding its id and actions, not profile data, answers or files.
