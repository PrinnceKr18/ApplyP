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
| M3 Job discovery | Planned |
| M4 Matching engine | Planned |
| M5 Resume, cover letter and question answering | Planned |
| M6 Browser agent (mock sites) | Planned |
| M7 Approval and submission | Planned |
| M8 Tracking dashboard | Planned |
| M9 Production readiness | Planned |

Nothing listed as planned exists yet. The earlier prototype (profile CLI, Greenhouse and
Lever fetchers) is kept unchanged for reference in `archive/prototype/`; its parts are
ported milestone by milestone.

## Repository layout

```text
backend/        FastAPI app, Celery workers, Alembic migrations, tests
frontend/       Next.js dashboard
mock-sites/     Fake application sites for browser-agent tests (M6)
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
starts the API on http://localhost:8000, a Celery worker, and the dashboard on
**http://localhost:3000**.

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

With the stack running and migrations applied:

```powershell
cd backend
pytest -m integration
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
- Submissions need a single-use token tied to your approval of that exact form (M7).
- CAPTCHA, MFA and login walls pause the agent for you; they are never bypassed (M6).
- Logs pass through a redaction filter that removes emails, phone numbers, tokens and
  sensitive fields (implemented: `backend/app/core/redaction.py`).
- Sensitive columns are encrypted with AES-256-GCM bound to their row
  (implemented: `backend/app/core/crypto.py`; wired to tables from M1).
