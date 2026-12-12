# ApplyP — System Architecture & MVP Plan

> Status: **APPROVED 2026-12-03** with the decisions in §13. M0 is implemented;
> everything else is planned unless the README's status table says otherwise.
> Date: 2026-12-03

---

## 0. Current state of this repository

| Area | What exists today | Verdict |
|---|---|---|
| Candidate profile | Pydantic schema (`profile/schema.py`), JSON file storage, CLI `init/validate/show` | **Keep** the schema; extend it and move storage to Postgres |
| Job model | `discovery/models.py` (`Job`) | **Keep**, extend (source ids, ATS type, closed status) |
| Connectors | Greenhouse + Lever public board APIs (stdlib `urllib`), no companies configured | **Port** to the connector interface (async `httpx`, rate limits) |
| Deduplication | SHA-256 of `title|company|location` | **Replace** with multi-stage dedup (§6.2) |
| Storage | SQLite `data/jobs/jobs.db` | **Replace** with PostgreSQL + pgvector |
| Pipeline | `discovery/pipeline.py` | **Broken**: an `IndentationError` stops it running. Will be rewritten |
| Tests | `test_profile.py`, `test_discovery.py` | Port to the new layout |
| Privacy | `candidate_profile.json` is gitignored; `jobs.db` is **not** | Fixed in M0 (`data/` and `*.db` ignored) |

In M0 the prototype moved unchanged to `archive/prototype/`; the profile schema and its tests were ported to `backend/`.

Since then M1–M8 have been built (see the README's status table and the "As built" notes in
each section): the browser agent, approval and submission work on the mock sites only.
Production readiness (M9) is **planned**, not implemented.

---

## 1. Guiding principles

1. **The code enforces safety, not the prompt.** "Never submit without approval",
   "never fabricate", "never answer legal questions" are enforced by code paths
   and validators. The LLM cannot reach them through any prompt.
2. **The LLM proposes and deterministic code decides.** LLMs extract, classify,
   draft and explain. Scores, state changes, submissions and fact checks are
   deterministic and testable.
3. **Every claim keeps its source.** Each sentence in a generated resume, cover
   letter or answer links back to a `profile_fact` id. Text with no source is
   rejected.
4. **Structured messages only.** Agents exchange Pydantic models, never free text.
5. **Respect the platforms.** Official or public APIs come first. Scraping is
   limited to sites that allow it. CAPTCHA, MFA and access controls are never
   bypassed.
6. **Test on mock sites first.** Browser automation is developed and evaluated
   against local mock ATS sites. No real application is ever used as a test.

---

## 2. High-level architecture

```mermaid
flowchart LR
  subgraph Client
    UI[Next.js 15 Dashboard<br/>React Query · shadcn/ui]
  end

  subgraph API["FastAPI (api container)"]
    AUTH[Auth & RBAC]
    REST[REST routers]
    SSE[SSE: live agent activity]
    GUARD[SubmissionGuard]
  end

  subgraph Orchestration
    ORCH[Orchestrator<br/>LangGraph + Postgres checkpointer]
    subgraph Agents
      PA[Profile Agent]
      DA[Discovery Agent]
      JA[Job Analysis Agent]
      RA[Resume Agent]
      QA[Question Agent]
      BA[Browser Agent]
      VA[Verification Agent]
      TA[Tracking Agent]
    end
  end

  subgraph Workers
    CW[Celery workers<br/>parse · discover · match · generate]
    BW[Browser worker<br/>Playwright, 1 context per application]
  end

  subgraph Data
    PG[(PostgreSQL 16<br/>+ pgvector)]
    RD[(Redis<br/>broker · pub/sub · rate limits)]
    FS[(Object storage<br/>MinIO / local, encrypted)]
  end

  subgraph External
    LLM[LLM provider<br/>pluggable]
    SRC[Job sources<br/>Greenhouse · Lever · Ashby · Adzuna · career pages]
    ATS[Application websites]
  end

  UI -- HTTPS/JSON --> REST
  UI -- EventSource --> SSE
  REST --> AUTH
  REST --> ORCH
  ORCH --> Agents
  Agents -- tasks --> CW
  BA -- browser jobs --> BW
  CW --> LLM
  CW --> SRC
  BW --> ATS
  GUARD -. approval token .-> BW
  API --> PG
  CW --> PG
  BW --> PG
  CW --> FS
  BW --> FS
  ORCH --> RD
  SSE --> RD
```

### 2.1 Component responsibilities

| Component | Responsibility |
|---|---|
| **Next.js frontend** | All nine screens, live activity feed over SSE, review/approval UI, resume diff viewer |
| **FastAPI API** | Auth, validation, REST contracts, starting and resuming agent runs, serving files to their owner only |
| **SubmissionGuard** | The only code path that can issue a single-use submit token. It requires an `approval` row whose `payload_hash` matches the form currently filled |
| **Orchestrator** | A LangGraph state machine for each application run. Persists checkpoints in Postgres, so a run survives a crash and resumes. Uses `interrupt()` for human-in-the-loop pauses |
| **Celery workers** | CPU and I/O work: resume parsing, connector polling, embeddings, scoring, document generation and rendering |
| **Browser worker** | A dedicated process that owns Playwright. One isolated `BrowserContext` per application. Headed mode, so a person can step in |
| **PostgreSQL + pgvector** | System of record, embeddings, audit log, LangGraph checkpoints |
| **Redis** | Celery broker, pub/sub for the activity feed, token-bucket rate limits per domain, cancel and pause flags |
| **Object storage** | Resumes, tailored documents, screenshots. Encrypted at rest. Accessed only through the API's authorization checks |
| **LLM gateway** | A provider-agnostic interface (`complete_structured(schema, messages)`) with retries, timeouts, token and cost logging, and PII redaction in logs |

---

## 3. Technology choices (pinned in M0)

| Layer | Choice | Notes |
|---|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async) + Alembic, asyncpg | |
| Tasks | Celery 5 + Redis 7 | Celery Beat for scheduled discovery and reminders |
| Orchestration | LangGraph + `langgraph-checkpoint-postgres` | Durable state, interrupts, retries |
| LLM | Provider interface. Adapters: OpenAI-compatible (OpenAI, Groq, local) and Anthropic | Structured output through JSON schema or tool calling |
| Embeddings | `fastembed` (ONNX) `BAAI/bge-small-en-v1.5` (384-d) | Runs locally, so no PII leaves the machine for embeddings |
| Parsing | `pypdf` / `pdfplumber`, `python-docx`, then LLM structuring | |
| Rendering | HTML/Jinja2 ATS template, then PDF through Playwright `page.pdf()`; DOCX through `python-docx` | Reuses Playwright, so no extra PDF engine is needed |
| Browser | Playwright (Python), Chromium | |
| Crypto | `cryptography` (AES-GCM field encryption), `argon2-cffi` for passwords | |
| Frontend | Next.js 15 (App Router), TypeScript, Tailwind, shadcn/ui, TanStack Query, Zod | API types generated from OpenAPI (`openapi-typescript`) |
| Infra | Docker Compose: `api`, `worker`, `beat`, `postgres`, `redis`, `minio`, `web`, `mock-sites`, `browser` | The browser worker runs in a container with a live view (see §12.1) |
| Observability | `structlog` JSON logs, OpenTelemetry traces, Sentry (optional) | Logs pass through a PII redaction filter |

---

## 4. Repository structure

The current `ai-job-application-agent/` folder becomes the ApplyP monorepo.
Existing code moves into `backend/`.

```text
ai-job-application-agent/            # (ApplyP monorepo)
├── backend/
│   ├── pyproject.toml
│   ├── alembic/                     # DB migrations
│   ├── app/
│   │   ├── main.py                  # FastAPI app factory
│   │   ├── core/                    # config, logging, security, crypto, redaction
│   │   ├── db/
│   │   │   ├── base.py, session.py
│   │   │   └── models/              # SQLAlchemy ORM (one file per aggregate)
│   │   ├── schemas/                 # Pydantic API + agent contracts
│   │   ├── api/v1/                  # routers: auth, profile, documents, jobs,
│   │   │                            #   matches, applications, approvals, runs,
│   │   │                            #   tracker, settings, events (SSE)
│   │   ├── services/                # business logic (no FastAPI imports)
│   │   │   ├── profile/             # parsing, fact extraction, gap analysis
│   │   │   ├── matching/            # requirement extraction, scorer, taxonomy
│   │   │   ├── documents/           # tailoring, cover letters, rendering, fact-check
│   │   │   ├── questions/           # classifier, answer bank, answer generation
│   │   │   ├── tracking/
│   │   │   └── submission_guard.py
│   │   ├── connectors/              # job-source plug-ins
│   │   │   ├── base.py              # JobSourceConnector protocol + registry
│   │   │   ├── greenhouse.py, lever.py, ashby.py, adzuna.py
│   │   │   ├── manual_import.py     # user-pasted URL / JD text
│   │   │   └── http.py              # rate limiting, robots.txt, retries
│   │   ├── browser/                 # automation engine
│   │   │   ├── session.py           # context lifecycle, isolation, parking
│   │   │   ├── observe.py           # a11y tree + DOM → FormModel
│   │   │   ├── field_mapper.py      # FormField → CanonicalField (rules → LLM)
│   │   │   ├── actions.py           # fill/select/check/upload with guardrails
│   │   │   ├── verify.py            # read-back + validation error detection
│   │   │   ├── blockers.py          # CAPTCHA / MFA / login wall detection
│   │   │   └── adapters/            # base.py, greenhouse.py, lever.py, generic.py
│   │   ├── agents/                  # one module per agent + orchestrator graph
│   │   │   ├── graph.py             # LangGraph definition
│   │   │   ├── state.py             # ApplicationRunState
│   │   │   └── profile_agent.py, discovery_agent.py, ... tracking_agent.py
│   │   ├── llm/                     # provider interface, adapters, prompts/
│   │   └── workers/                 # celery_app.py, tasks/*.py, browser_worker.py
│   └── tests/
│       ├── unit/
│       ├── integration/             # DB + API (testcontainers)
│       └── e2e/                     # browser agent vs mock-sites
├── frontend/
│   ├── app/(auth)/, app/(dashboard)/{dashboard,profile,discover,recommended,
│   │        resume-studio,queue,tracker,activity,settings}/
│   ├── components/ (ui/ = shadcn), lib/api/ (generated client), hooks/
│   └── package.json
├── mock-sites/                      # Local fake ATS sites for testing
│   ├── greenhouse_like/, lever_like/, multistep_wizard/,
│   ├── captcha_wall/, login_wall/, validation_errors/,
│   └── prompt_injection/            # JD + form with hostile instructions
├── evals/                           # datasets + runners + reports (§11)
├── infra/
│   ├── docker-compose.yml, docker-compose.dev.yml
│   └── docker/ (api.Dockerfile, worker.Dockerfile, web.Dockerfile)
├── config/
│   ├── scoring.yaml                 # match weights & thresholds
│   ├── skills_taxonomy.yaml         # aliases: "JS"→JavaScript, "k8s"→Kubernetes
│   └── sources.yaml                 # enabled connectors + company boards
├── docs/ (ARCHITECTURE.md, API.md, SECURITY.md, RUNBOOK.md)
├── .env.example
└── README.md
```

---

## 5. Database schema (PostgreSQL)

All tables have `id UUID PK`, `created_at` and `updated_at`.
`🔒` marks columns encrypted at the application level (AES-GCM; key from env or KMS).

### 5.1 Identity and profile

| Table | Key columns |
|---|---|
| `users` | `email` (citext, unique), `password_hash` (argon2id), `is_active`, `is_verified`, `role`, `privacy_consent_at`, `privacy_notice_version`, `wrapped_data_key` (user's AES key, wrapped by the master key) |
| `user_sessions` | `user_id`, `token_hash`, `csrf_hash`, `expires_at`, `last_seen_at`, `revoked_at`, `user_agent` |
| `candidate_profiles` | `user_id` (1:1), `revision` (optimistic concurrency), `personal_encrypted` 🔒 (name, email, phone, links), `document` JSONB: every other section of the validated profile (summary, education, experience, projects, skills, certifications, achievements, preferences). `application_policy` is fixed to `review_required` by the schema |
| **`profile_facts`** | `user_id`, `kind` (summary / education / experience_bullet / project_description / project_outcome / skill / certification / achievement), `owner_id` (the item the fact belongs to), `ordinal`, `text`, `structured` JSONB (role, dates, technologies…), `embedding vector(384)` (filled in M4). The id is `uuid5(user, owner, kind, text)`, so unchanged facts keep their id across saves |
| `documents` | `user_id`, `kind` (source_resume / tailored_resume / cover_letter / supporting), `storage_key`, `sha256`, `mime`, `size`, `parent_document_id`, `job_id?`, `status` (draft / approved / archived), `content_json` (structured resume) |
| `answer_bank` | `user_id`, `canonical_question`, `question_category`, `answer` 🔒, `embedding`, `is_sensitive`, `approved_at` |

**Change made in M1:** the sections are stored as one validated JSONB document instead of
seven child tables (`education`, `experiences`, `projects`, `skills`, `certifications`,
`achievements`). The sections are only ever read and written as a whole, Pydantic validates
them, and the queryable, citable layer is `profile_facts`.

The **atomic `profile_facts` table** is the core of factual accuracy. Every
generated claim must cite one or more fact ids. RAG retrieval runs over this
table.

### 5.2 Jobs and matching

| Table | Key columns |
|---|---|
| `companies` | `name`, `normalized_name` (unique), `domain`, `careers_url`, `ats_type` |
| `job_sources` | `connector` (greenhouse / lever / ashby / adzuna / manual), `config` JSONB (board token etc.), `enabled`, `rate_limit_per_min`, `last_run_at`, `last_status` |
| `jobs` | `company_id`, `title`, `normalized_title`, `location_raw`, `locations` JSONB, `remote_type`, `employment_type`, `experience_min`, `experience_max`, `description_html` (sanitized), `description_text`, `apply_url`, `ats_type`, `posted_at`, `first_seen_at`, `last_seen_at`, `status` (open / closed), `fingerprint` (indexed), `embedding vector(384)` |
| `job_postings` | `job_id`, `source_id`, `source_job_id`, `source_url`, `raw` JSONB. Unique on (`source_id`, `source_job_id`). One row for each place the job was seen, so a job listed on two sources is stored once |
| `job_requirements` | `job_id`, `extractor_version`, `required_skills` [], `preferred_skills` [], `min_years`, `degree_requirements` [], `eligibility_constraints` [] (graduation year, location, work authorization), `responsibilities` [] |
| `match_results` | `user_id`, `job_id`, `profile_version`, `scoring_config_version`, `overall` 0–100, `components` JSONB, `matched_skills`, `missing_required`, `missing_preferred`, `eligibility_issues`, `recommendation` (strong / possible / poor), `explanation`, `evidence` JSONB (fact ids) |
| `saved_searches` | `user_id`, `query` JSONB, `schedule_cron`, `last_run_at` |

### 5.3 Applications, agents and approvals

| Table | Key columns |
|---|---|
| `applications` | `user_id`, `job_id` (unique per user, which prevents duplicate applications), `state` (enum, §7.2), `resume_document_id`, `cover_letter_document_id`, `current_run_id`, `submitted_at`, `external_ref` |
| `application_answers` | `application_id`, `question_text`, `field_key`, `category`, `answer` 🔒, `source` (profile / answer_bank / generated / user), `cited_fact_ids` [], `needs_user_input`, `is_sensitive`, `approved` |
| `agent_runs` | `application_id?`, `kind` (discovery / prepare / fill / submit), `status` (queued / running / paused / waiting_human / succeeded / failed / cancelled), `langgraph_thread_id`, `attempt`, `error_code`, `error_detail`, `started_at`, `ended_at` |
| `agent_events` | `run_id`, `agent`, `step`, `level`, `message` (user-visible), `payload` JSONB (redacted), `ts`. Feeds the Agent Activity screen |
| `form_snapshots` | `application_id`, `run_id`, `step_index`, `page_url`, `fields` JSONB (label, type, canonical key, value preview, source, status), `screenshot_key`, `payload_hash` (SHA-256 of the normalized field values and document hashes) |
| `human_interventions` | `run_id`, `reason` (captcha / mfa / login / missing_answer / sensitive_question / unknown_field), `details`, `resolved_at`, `resolution` |
| `approvals` | `application_id`, `payload_hash`, `decision` (approve / edit / reject), `user_id`, `comment`, `submit_token_hash`, `token_used_at`, `ts` |
| `application_status_history` | `application_id`, `from_state`, `to_state`, `actor` (agent / user), `note`, `ts` |
| `notes`, `reminders` | `application_id`, `body` / `due_at`, `done` |
| `audit_log` | Append-only: `user_id`, `actor`, `action`, `entity_type`, `entity_id`, `metadata` (redacted), `prev_hash`, `hash` (a hash chain that makes tampering evident) |
| `site_credentials` *(post-MVP)* | `user_id`, `domain`, `username` 🔒, `secret` 🔒. Passwords are never stored in plaintext. In the MVP the user logs in manually and only the browser profile/cookies are kept |

---

## 6. Module design

### 6.1 Candidate Profile Intelligence (Profile Agent)
1. Upload PDF or DOCX. Store the original and its SHA-256.
2. Extract the text (`pdfplumber` / `python-docx`). An LLM structures it into
   `CandidateProfileDraft` (strict schema, `extra="forbid"`).
3. **Grounding check.** Every extracted entity must occur in the source text
   (fuzzy span match). Unmatched items are flagged and never silently kept.
4. The user reviews and edits the draft, then confirms it. Confirming writes the
   tables and `profile_facts`, and stores the embeddings.
5. **Gap analysis.** Missing contact details, projects without outcomes, and
   skills listed without any supporting fact. Skills frequently required by the
   user's target roles but absent from the profile (from the aggregated
   `job_requirements`) are listed as suggestions to *learn*, never added to the
   profile.

### 6.2 Job Discovery (Discovery Agent)

The connector contract (`connectors/base.py`):
```python
class JobSourceConnector(Protocol):
    name: str
    access_method: Literal["official_api", "public_board_api", "user_import", "permitted_html"]
    async def search(self, query: JobQuery, cfg: SourceConfig) -> AsyncIterator[RawPosting]: ...
    def normalize(self, raw: RawPosting) -> NormalizedJob: ...
```
The shared `http.py` handles per-domain token buckets in Redis, `robots.txt`
checks for HTML fetches, exponential backoff, an honest `User-Agent`, and caching
with ETag / If-Modified-Since.

**Source policy, stated plainly:**

| Source | Method | MVP? |
|---|---|---|
| Greenhouse boards | Public Job Board API (published for this purpose) | ✅ |
| Lever boards | Public Postings API | ✅ |
| Ashby boards | Public posting API | ✅ |
| Adzuna (has India coverage) | Official API with a key | ✅ |
| Company career pages | Detect the ATS (Greenhouse, Lever, Ashby, Workday…) and use that board; generic HTML only where robots.txt allows | Partial |
| LinkedIn, Naukri, Indeed, Wellfound | Their terms prohibit automated scraping or applying. Supported **only through user import**: the user pastes a job URL or JD text, and the system parses what the user supplied. No logged-in scraping | Import only |

**Deduplication:**
1. Exact: (`source`, `source_job_id`).
2. Canonical URL: strip tracking parameters and resolve to the ATS URL.
3. Fingerprint: normalized `company|title|location` (stopwords and seniority
   tokens normalized).
4. Near-duplicates: embedding cosine ≥ 0.95 within the same company in a 30-day
   window. These become `job_postings` under the same `job`.

**As built in M3 (2026-12-05):** connectors for Greenhouse, Lever, Ashby and Adzuna
(`backend/app/discovery/`); `PoliteClient` does the robots.txt checks (RFC 9309: 4xx = no
rules, 5xx = stay away), a Redis-held per-host slot for pacing, Crawl-delay, Retry-After and
backoff. Dedup steps 1–3 are implemented; step 4 waits for M4's embeddings. Changes from the
table design above: postings are unique on (`connector`, `source_job_id`) rather than
(`source_id`, `source_job_id`), so a job reached through a pasted link and through a board is one
posting; jobs pasted as text carry `owner_user_id` and are visible only to that user; a
`discovery_runs` table records each run; a board that suddenly returns nothing does not close
its jobs. `saved_searches` and generic career-page HTML reading are not built.

### 6.3 Matching Engine (Job Analysis Agent)

Two stages, so the score is reproducible:
1. **Requirement extraction (LLM, structured, cached per `job_id` + extractor version).**
   Produces the `job_requirements` row. The JD text is wrapped as untrusted data (§9.2).
2. **Deterministic scoring.** Weights come from `config/scoring.yaml`:

| Component | Default weight | Method |
|---|---|---|
| Required skills | 35 | Skills normalized through the taxonomy, then exact or alias match; partial credit when an embedding match is ≥ 0.85 |
| Preferred skills | 10 | Same method |
| Semantic relevance | 20 | Cosine of the JD embedding against the top-k `profile_facts` |
| Experience fit | 15 | Candidate months (experience + internships) against `min_years`; fresher curve |
| Education | 10 | Degree, branch and graduation-year constraints |
| Location / work mode | 10 | Against preferences |

**Hard eligibility gates** (graduation year outside the allowed range, more than
2 years of experience missing, a location the user excluded) cap the
recommendation at *Possible* or *Poor* and appear in `eligibility_issues`.

The LLM writes only the **explanation**, from the computed components, and cites
matched facts. It cannot change the number. Every result stores its config
version, and the UI states that a score is a guide and does not guarantee
eligibility.

**As built in M4 (2026-12-07):** `backend/app/matching/` (taxonomy, embeddings, requirements,
scoring) and `backend/app/services/matching.py`. Differences from the design above:
- Embeddings use `fastembed` (ONNX) instead of `sentence-transformers`: same model, no PyTorch
  in the image. Only the worker loads the model; the API never does.
- Skills match exactly or by alias after normalization. There is **no embedding partial
  credit** for related skills yet. Soft skills are shown but not scored.
- Without an LLM, or past the per-refresh LLM budget (`llm_extractions_per_refresh`, 25), or
  after an LLM failure in a refresh, requirements come from keyword rules over the taxonomy.
  Stored requirements are re-read when the description, the extractor version or the
  availability of an LLM changes.
- LLM-extracted values are kept only if the description supports them (skills found in the
  text, numbers present, degree words present); the rest are listed as `dropped`.
- The overall score is fit (skills, relevance) × eligibility (experience, education,
  location) rather than one weighted mean, so a job with no restrictions doesn't score well
  just for being unrestricted. A "role" component (target-role words in the job title,
seniority words ignored, developer = engineer) was added to fit; a job that lists no skills
is judged on role and relevance, or capped at 40 when the user has no target roles. Relevance
  (fact-to-job cosine) is calibrated 0.55→0, 0.72→100 from live data; on bge-small it barely
  separates related from unrelated roles, so it is a minor signal.
- Extra caps: none of the required skills means *Poor*; a remote job listed only for other
  countries is treated as outside your locations.
- Recommendations: open jobs passing the preference filters, nearest to the mean of the
  user's fact embeddings (pgvector HNSW with iterative scan), scored in a Celery task whose
  progress is kept in Redis (`reco:{user}`).
- The AI explanation gets numbered facts (F1…) and the computed breakdown only; it is
  rejected if it states a number not in that data, and strengths that cite no fact are dropped.
- `evals/requirements/` holds 12 fictional, hand-labeled job descriptions and a runner for skill
  precision/recall. Baseline for the keyword extractor: F1 0.97. The labels were written by the
  same author as the taxonomy, so this overstates quality on real postings.

### 6.4 Resume and Cover Letter (Resume Agent + Verification Agent)
- A tailored resume is a **selection, ordering and rewording of existing facts**.
  It is not free generation. The LLM returns `TailoredResume { sections[].items[]
  { text, cited_fact_ids[] } }`.
- **Fact-check validator (deterministic):**
  - every item cites at least one valid fact owned by this user;
  - every technology, organization, date, number and degree in the text is found
    in the cited facts (entity extraction plus the taxonomy);
  - no skill appears that the profile lacks;
  - dates and titles are compared character for character with the source.
  Any violation means the item is regenerated once and otherwise dropped.
  Violations are reported, never patched over silently.
- Cover letter: same citation model. Company-specific statements may come only
  from the JD and company metadata, and the citation records that.
- Rendering: one ATS-friendly single-column template (no tables, no images,
  standard headings) to PDF and DOCX.
- Resume Studio shows a side-by-side diff (original against tailored) and a
  per-item citation popover. A tailored document can be used only after the user
  approves it.

**As built in M5 (2026-12-07):** `backend/app/documents/` (factcheck, tailor, cover_letter,
questions, render) and `backend/app/services/{generated,questions}.py`. Differences from the
design above:
- The LLM never writes titles, organizations, dates, education or certifications: they are
  copied from the profile when the document is assembled, so there is nothing to compare.
  It returns lines per entry (E1…, P1…) citing numbered facts (F1…).
- The validator checks each line's numbers (digits, "3x", number words), taxonomy skills,
  capitalized names and acronyms (whole words; plurals and possessives allowed) and degree
  words against the cited facts and their context (role, organization, technologies). A line
  must cite facts of the entry it is listed under. A sentence about the job must quote the
  posting exactly, and a sentence that cites profile facts can't borrow skills or numbers from
  a quote. Names may also come from the job title and company. It is strict on purpose: fair
  rewordings are sometimes rejected. **Limit:** it checks entities, not meaning, so lower-case
  embellishments ("production-ready", "scalable", "led") can pass; the user's review is the
  safeguard for those, which is why every document needs approval.
- Failing lines go back to the LLM once with the problems; lines still failing are dropped and
  listed in the document's report. A cover letter with no passing sentence fails.
- Without an LLM, resumes use the candidate's own lines verbatim, ordered by how many of the
  job's skills they mention. Cover letters need an LLM.
- PDF is rendered with reportlab (DejaVu Sans in the image) and DOCX with python-docx, not
  through Playwright: no browser is needed in the API image. Personal details are added only at
  render time and never reach the LLM.
- Approval is per document (`draft → approved`); a draft whose cited facts no longer exist
  can't be approved. Only approved documents can be downloaded.
- `evals/documents/adversarial.yaml`: 25 fabrications and 10 faithful rewordings, run by the
  unit tests.
- The LangGraph "prepare" graph is moved to M6, where it joins the browser steps; in M5 each
  document is one Celery task.

### 6.5 Browser Agent

```
open(apply_url) ─▶ detect blockers ─▶ adapter.locate_form()
   ▲                                       │
   │                     ┌─────────────────▼─────────────────┐
   │                     │ OBSERVE  a11y tree + DOM → FormModel│
   │                     │ MAP      field → CanonicalField     │
   │                     │ RESOLVE  value from profile/bank/docs│
   │                     │ ACT      fill/select/check/upload    │
   │                     │ VERIFY   read-back + error scan      │
   │                     └─────────────────┬─────────────────┘
   │         next step exists & not submit │      unresolved fields / blocker
   └───────────────────────────────────────┤──────────────▶ PAUSE (human)
                                           ▼
                           reached final submit control
                                           ▼
                      snapshot + payload_hash → STOP, await approval
```

- **FormModel**: for each field, `label`, `name`, `role`, `input_type`, `required`,
  `options[]`, `help_text`, `section`, and a stable `locator` (role + accessible
  name preferred; CSS fallback).
- **Field mapping**: (1) adapter overrides, (2) regex and synonym rules over
  ~60 canonical keys (`first_name`, `email`, `phone`, `linkedin`, `resume_upload`,
  `graduation_year`, `notice_period`, `expected_ctc`, `work_authorization`,
  `eeo_*`, `consent_*`, `free_text_question`…), (3) an LLM classifier whose
  output is **constrained to the enum** and includes a confidence. Low
  confidence becomes `unknown`, which goes to a human.
- **Value resolution policy:**

| Category | Behaviour |
|---|---|
| Identity and contact, links, education | Auto-fill from the profile |
| Resume and cover letter upload | Only the documents approved for this application |
| Free-text questions | Question Agent draft, citing facts; always shown in review |
| Salary, notice period, relocation | From the user's saved answers only; otherwise ask |
| Work authorization, visa, legal declarations, EEO, disability, gender, caste or category, consent checkboxes | **Never auto-answered** unless the user saved that exact answer and marked it reusable. Consent and declaration boxes are always left for the user |

- **Adapters** (`browser/adapters/base.py`): `matches(url, page)`,
  `locate_form`, `iter_steps`, `is_final_submit(locator)`, `field_overrides`,
  `upload_strategy`. The MVP has `GreenhouseAdapter`, `LeverAdapter` and
  `GenericAdapter`. Workday and others come later.
- **Blockers**: CAPTCHA (reCAPTCHA, hCaptcha and Turnstile iframes, challenge
  text), MFA or OTP prompts, and login walls. The run is set to `waiting_human`,
  an intervention is raised, and the user acts in the visible browser window and
  clicks *Resume*. The system never tries to solve these.
- **Submit control**: `actions.py` refuses to click any element that the adapter
  or the heuristic flags as final submit ("Submit", "Apply", "Send application",
  `type=submit` on the last step) unless it holds a valid single-use token from
  SubmissionGuard. The LLM has no tool that clicks arbitrary elements by
  free-form choice.
- **Screenshot and vision fallback**: **post-MVP.** The MVP relies on DOM and the
  accessibility tree and hands over to a human when they are not enough.

**As built in M6 (2026-12-07):** `backend/app/browser/` (`observe.js` + `formmodel` observe,
`fields` + `mapping` map, `resolve` resolves, `actions` acts and fences, `engine` runs the
loop, `blockers`, `adapters`, `service`), `backend/app/services/applications.py`, the
`browser` and `mock-sites` containers. Differences from the design above:
- **Mock sites only.** The browser context routes every request through a host fence
  (`APPLYP_BROWSER_ALLOWED_HOSTS`, default `mock-sites`); an application can be created only
  for a job whose apply URL is on an allowed host. Real employers' sites come after M7.
- **No submit at all in M6.** `actions.py` exposes fill, select, check a radio, set files, and
  press a button that the adapter classifies as "next" and *not* as final submit (a broad
  pattern: submit, apply, send, finish, confirm, sign in, …, or `type=submit` without a next
  label). Checkboxes are never ticked by the agent. M7 adds the SubmissionGuard token.
- **The agent runs as a long-lived asyncio service**, not a Celery task: it keeps a run's
  browser open while the run waits for the user (CAPTCHA, sign-in, answers), which a Celery
  task could not do without holding a worker. Commands (`start`, `resume`, `cancel`) arrive on
  the Redis list `browser:commands`. Each run is a LangGraph graph (`fill → pause → fill`,
  `interrupt()` for the pause) with an in-memory checkpointer: the browser page *is* the
  state, so a checkpoint could not outlive the process anyway. On restart, runs the old process
  held are marked failed ("start again"), never silently resumed; queued runs are picked up.
- **The "prepare" graph (moved here from M5)** is the run graph above, minus document writing:
  the agent may upload only documents the user approved, so tailoring stays a step the user
  starts and approves before the run; the run prepares (renders approved documents, loads
  answers), fills, and pauses. The Postgres checkpointer of §3 is not used yet (see above); M7
  adds the approval and submit nodes.
- **One run at a time per browser container** (one virtual display, one live view); others
  queue. Paused runs close after `browser_idle_timeout_s` (30 min). Scaling is more
  containers, per §12.1.
- **Sensitive answers never come from the answer bank** (stricter than the table above): work
  authorization, visa, legal, EEO and category fields are filled only from the answer the user
  gives for that application. Salary, notice, start date, relocation and years of experience
  come from the bank or the user, never from the AI.
- **Field mapping**: ~45 canonical keys (`backend/app/browser/fields.py`); the rule layer
  reaches 100% on the 70 labelled mock-form fields (`evals/forms/`), so the LLM classifier
  (constrained to the keys, confidence ≥ 0.8) is a fallback for unseen labels.
- **Live view**: Xvfb + x11vnc + websockify in the browser container; the API proxies the noVNC
  page and WebSocket only to the run's owner (session cookie + Origin check) and only while the
  run is running or waiting. Port 6080 is not published.
- **Records**: `applications`, `agent_runs`, `agent_events` (the activity feed, streamed over
  SSE), `form_snapshots` (per page: fields, values, sources, encrypted; a screenshot, encrypted),
  `human_interventions`, `application_answers` (encrypted), `application_status_history`
  (migration 0008). A SHA-256 `payload_hash` over the filled values (files by content) is stored
  when the agent stops before submit, for M7's approval to bind to.
- On this development machine Playwright's Chromium runs only in Docker (the browser image);
  the eval and browser tests are run there.

### 6.6 Question Intelligence (Question Agent)
`classify → retrieve → draft → validate → decide`
- Categories: motivation, suitability, project experience, salary,
  notice/availability, work authorization, demographic, legal or consent,
  other.
- Sensitive categories (salary, notice, authorization, demographic, legal)
  never reach the generator. They resolve from `answer_bank` or go to the user.
- Motivation and project answers use RAG over `profile_facts` plus the JD, and
  pass the same fact-check validator as resumes.
- Answers the user approves can be saved to `answer_bank`. Retrieval uses the
  question embedding (≥ 0.9) and still needs approval for each application.

**As built in M5:** classification is rule-based (regular expressions, sensitive categories
checked first and matched broadly), so a sensitive question never reaches the LLM; the LLM can
also flag a question as sensitive. The answer bank is matched by text similarity of the
normalized question (`SequenceMatcher` ≥ 0.9, same category), not embeddings: the API process
doesn't load the embedding model. Answers are encrypted per user (AES-GCM, bound to the row).
Drafted answers cite facts and pass the same validator. A bank answer is shown as a
suggestion; using it in an application needs approval in M7.

### 6.7 Human Approval (SubmissionGuard)
1. Filling ends with a `form_snapshot` and a `payload_hash`.
2. The review screen shows the company, title, JD, score, documents (with
   preview), every answer with its source, and screenshots of every step.
3. **Approve**: writes an `approvals` row with that hash and issues a single-use
   `submit_token` (5-minute TTL; only its hash is stored).
4. Before clicking submit, the browser worker **re-observes the form, recomputes
   the hash** and asks the guard to redeem the token. On any mismatch (the page
   changed, the session expired, a field was edited) it aborts and returns to
   review.
5. **Edit**: changes go back into the run, which re-fills, takes a new snapshot
   and needs a new approval. **Reject**: the application closes and the browser
   context is discarded.
6. Every step is written to `audit_log`.

**As built in M7 (2026-12-11):** `backend/app/services/submission.py` (the guard),
`backend/app/browser/permit.py`, the submit path in `backend/app/browser/service.py`, table
`approvals` and the submission columns on `applications` (migration 0009). Differences from
the design above:
- **Submitting replays the approved values.** Approving creates a `submit` run. The browser
  opens the form again and fills each field *only* with the value from the approved fill run's
  snapshot (no mapping, no AI, no profile lookup); a field that wasn't in the approved form is
  left empty. It then recomputes the hash, and the guard redeems the token: one `UPDATE … WHERE
  redeemed_at IS NULL RETURNING` (so a token works once, even under a race), then token hash,
  expiry, application state, payload hash and host are checked. Only then does it get a
  `SubmitPermit`, which `actions.press_submit` requires and consumes (single use, bound to the
  hash). After the permit is issued, cancelling no longer interrupts the click.
- **The hash covers the form's structure too**: `[step, field, type, required, value]` for
  every field, files by content, blanks as "". PDFs are rendered with ReportLab's `invariant`
  mode so the same approved document hashes the same on both runs.
- **Back to review instead of a dead end.** A mismatch, an expired or invalid token, a cancel
  or a failure records the approval's outcome and returns the application to
  `ready_for_review` showing the approved fill, so the user can look again and approve again.
- **Consent boxes**: a required declaration pauses the run; the box is ticked only when the user
  ticks it in ApplyP (stored as their answer). `actions.apply` refuses any checkbox not chosen by
  the user.
- **Confirmation**: the page after submitting is kept as a last snapshot (text and screenshot).
  `adapters.confirmation` decides whether it looks like a confirmation; if it can't tell, the
  application is still `submitted` (the click happened) with a warning to check the site.
- **No automatic retry after a restart mid-submit**: the run is marked failed with a note to
  check the site, because the click may already have happened.
- **Editing** a single value on the review screen is not built; the user fills again (answers
  are kept) and reviews the new result.
- **Mock-site server** (`mock-sites/server.py`): forms post to `/apply`, which keeps only the
  form path and field names (values discarded) so tests can check "submitted exactly once".

### 6.8 Tracking (Tracking Agent)
- The state machine (§7.2) is the single source of status. Manual updates go
  through the same transition validator.
- Dashboard KPIs, timeline, per-company history, source analytics, notes,
  reminders (Celery Beat), search and filters, and CSV export (streamed and
  scoped to the user).
- Reading email or recruiter replies to update statuses automatically: **post-MVP**.

**As built in M8 (2026-12-12):** `backend/app/services/tracking.py`, `account.py`, the
`tracking` and `account` routers, tables `application_notes` and `reminders` and
`applications.submitted_via` (migration 0010). Differences from the design above:
- **Statuses after submitting** are `under_review`, `interview`, `offer` and `rejected`
  (offer and rejected are final). The user sets them; `transition` validates them like every
  other state change and writes `application_status_history`. `transition` also refuses
  `submitted` from anything but `submitting` unless the actor is the user.
- **"I applied myself"** records an application made outside ApplyP (`submitted_via =
  "manual"`) for any job the user can see, from `docs_review`, `failed` or `rejected_by_user`, or
  as a new application. Nothing is sent. Such a record can be removed; agent submissions can't.
- **Reminders are in-app only**: shown when due (dashboard, tracker, the application). There is
  no Celery Beat job, because there is nothing to send yet; email or push is post-MVP.
- **Analytics** are computed per request from the user's own rows (counts, rates, median days
  from submitted to the first response status, the last 8 weeks, by source). The funnel's
  "Filled" counts applications whose fill run reached the submit button.
- **CSV** is streamed, scoped to the user, UTF-8 with a BOM, and prefixes cells that start with
  `= + - @` (or a tab / carriage return) with `'` so a spreadsheet won't run them. Notes' text is
  left out; the full data export has it.
- **Export and deletion** need the password again (5 wrong attempts an hour per account).
  Export is a ZIP of decrypted JSON plus the uploaded files (screenshots left out). Deletion
  cancels the user's agent runs, revokes sessions, deletes the user (rows go by cascade) and the
  user's storage folder. Audit entries stay (append-only chain).
- **Audit page**: the user's own entries, newest first; "Check integrity" recomputes the whole
  chain (`audit.verify_chain`), which is linear in the log's size.

---

## 7. Agent communication workflow

### 7.1 Orchestrated application run

```mermaid
sequenceDiagram
  autonumber
  actor U as User
  participant API
  participant O as Orchestrator (LangGraph)
  participant JA as Job Analysis
  participant RA as Resume Agent
  participant QA as Question Agent
  participant VA as Verification
  participant BW as Browser Agent
  participant G as SubmissionGuard
  participant T as Tracking

  U->>API: Shortlist job → "Prepare application"
  API->>O: start_run(application_id)
  O->>JA: AnalyzeRequest{job_id, profile_version}
  JA-->>O: MatchResult
  O->>RA: TailorRequest{job_reqs, fact_ids}
  RA-->>O: TailoredResume + CoverLetter (cited)
  O->>VA: FactCheckRequest
  VA-->>O: FactCheckReport{violations:[]}
  O-->>U: interrupt: approve documents
  U->>API: approve documents
  API->>O: resume(thread)
  O->>BW: FillRequest{apply_url, docs, profile_view}
  loop each form step
    BW->>BW: observe → map → resolve
    BW->>QA: QuestionBatch{unmapped free-text fields}
    QA-->>BW: Answers{answer, cited_fact_ids, needs_user}
    BW->>BW: act → verify
  end
  alt blocker or missing input
    BW-->>O: HumanNeeded{reason}
    O-->>U: interrupt: intervene
    U->>API: resolved
    API->>O: resume(thread)
  end
  BW->>VA: VerifyForm{snapshot}
  VA-->>O: FormReport{payload_hash, issues}
  O-->>U: interrupt: review application
  U->>API: Approve
  API->>G: issue_token(application_id, payload_hash)
  G-->>O: submit_token
  O->>BW: SubmitRequest{token}
  BW->>G: redeem(token, recomputed_hash)
  G-->>BW: ok
  BW->>BW: click final submit, capture confirmation
  BW-->>O: SubmitResult
  O->>T: record SUBMITTED
```

All messages are Pydantic models in `app/schemas/agents.py`, carry `run_id` and
`schema_version`, and are persisted in the checkpoint.
**Reliability**: every node has a timeout and a retry policy (exponential
backoff, capped; LLM calls retry on transient or schema errors). Nodes are
idempotent through an idempotency key in the form `run_id:node:attempt`.
Cancel and pause flags in Redis are checked between browser actions.

### 7.2 Application state machine

```mermaid
stateDiagram-v2
  [*] --> SHORTLISTED
  SHORTLISTED --> PREPARING
  PREPARING --> DOCS_REVIEW
  DOCS_REVIEW --> PREPARING: edit
  DOCS_REVIEW --> FILLING: docs approved
  FILLING --> WAITING_HUMAN: captcha / mfa / missing answer
  WAITING_HUMAN --> FILLING: resolved
  FILLING --> READY_FOR_REVIEW
  READY_FOR_REVIEW --> FILLING: edit
  READY_FOR_REVIEW --> APPROVED: approve
  READY_FOR_REVIEW --> REJECTED_BY_USER: reject
  APPROVED --> SUBMITTING
  SUBMITTING --> SUBMITTED
  SUBMITTING --> READY_FOR_REVIEW: hash mismatch
  SUBMITTED --> UNDER_REVIEW
  UNDER_REVIEW --> INTERVIEW
  UNDER_REVIEW --> REJECTED
  INTERVIEW --> OFFER
  INTERVIEW --> REJECTED
  OFFER --> [*]
  PREPARING --> FAILED
  FILLING --> FAILED
  FAILED --> PREPARING: retry
```

---

## 8. API contracts (v1, summary)

All endpoints sit under `/api/v1`, use JSON, and require auth except auth
routes. Errors follow RFC 7807 problem+json.

| Method & path | Purpose |
|---|---|
| `POST /auth/register`, `/auth/login`, `/auth/logout`, `GET /auth/me` | Session cookie (httpOnly, SameSite=Lax) |
| `GET/PUT /profile`, `GET /profile/gaps` | Profile CRUD and gap analysis |
| `POST /documents/resume` (multipart) → `{document_id, parse_run_id}` | Upload and parse |
| `GET /profile/drafts/{id}`, `POST /profile/drafts/{id}/confirm` | Review the parsed draft |
| `GET/PUT /preferences` | Job preferences |
| `GET /sources`, `PUT /sources/{id}` | Connector configuration |
| `POST /discovery/runs` → `run_id`; `POST /jobs/import` `{url? , text?}` | Discovery and manual import |
| `GET /jobs?q=&location=&type=&posted_within=&min_score=&page=` | Search |
| `GET /jobs/{id}`, `GET /jobs/{id}/match` | Detail and explainable score |
| `POST /applications` `{job_id}` → 409 if one already exists | Shortlist (prevents duplicates) |
| `POST /applications/{id}/prepare` | Start the preparation run |
| `GET /applications/{id}/documents`, `POST .../documents/{doc_id}/approve`, `GET .../diff` | Resume Studio |
| `POST /applications/{id}/fill` | Start the browser run |
| `GET /applications/{id}/review` | Full review payload, including `payload_hash` |
| `POST /applications/{id}/approval` `{decision, payload_hash, comment?, edits?}` | Approve, edit or reject |
| `POST /runs/{id}/pause`, `/resume`, `/cancel`; `POST /interventions/{id}/resolve` | Run control |
| `GET /events/stream?run_id=` (SSE) | Live activity |
| `PATCH /applications/{id}/status`, `POST .../notes`, `POST .../reminders` | Tracking |
| `GET /tracker/stats`, `GET /tracker/export.csv` | Dashboard and CSV |
| `GET /me/export`, `DELETE /me` | Data portability and deletion |

---

## 9. Security and privacy

### 9.1 Data protection
- Argon2id passwords, httpOnly session cookies, CSRF tokens on unsafe methods,
  and rate-limited login.
- Every query is scoped by `user_id` (enforced in the repository layer and
  covered by tests for cross-user access).
- AES-GCM encryption for the 🔒 columns; documents are encrypted in object
  storage. Keys come from env (MVP) and are designed to move to a KMS later.
- A logging redaction filter removes emails, phone numbers, tokens and 🔒
  fields. Prompts and responses are logged only as hashes and lengths unless
  debug is enabled locally.
- Browser isolation: one `BrowserContext` per application, a persistent profile
  directory per user and domain (encrypted volume), no shared cookies, and
  everything wiped on reject or delete.
- `DELETE /me` cascades through every table, the object storage, the browser
  profiles and the LangGraph checkpoints.

### 9.2 Prompt-injection defence
- JDs and page text go into prompts only inside a delimited
  `<untrusted_content>` block, under a system rule that it is data.
- **Structural defence, the one that matters most**: agents that read untrusted
  content have no side-effecting tools. Their output is schema-validated (enums
  and length limits), so injected text cannot change control flow. Navigation
  is limited to the apply domain and its known ATS redirects.
- Injection heuristics flag suspicious JDs in the UI. The `mock-sites/prompt_injection`
  site and its eval set check this in CI.

---

## 10. User interface (screens → MVP coverage)

| Screen | MVP content |
|---|---|
| Dashboard | KPI cards, pipeline funnel, recent activity, the "agent is currently doing…" banner |
| My Profile | Upload, parsed-draft review, editable sections, gaps, answer bank, preferences |
| Discover Jobs | Search and filters, manual URL/JD import, source status |
| Recommended Jobs | Ranked list with score breakdown, missing skills, eligibility warnings, Shortlist |
| Resume Studio | Original vs tailored diff, citations, cover letter editor, approve |
| Application Queue | Applications by state; Review panel with screenshots, answers, Approve / Edit / Reject |
| Application Tracker | Table and timeline, status updates, notes, reminders, CSV |
| Agent Activity | Live SSE feed per run, interventions, Pause / Resume / Stop |
| Settings | Sources, LLM provider, scoring weights, privacy (export / delete) |

---

## 11. Testing and evaluation

| Metric | How it is measured |
|---|---|
| Resume parsing accuracy | 20 labeled resumes; field-level precision and recall |
| Requirement extraction | 50 labeled JDs (Indian entry-level roles); skill F1 |
| Match ranking | Pairs ranked by a human; precision@10, NDCG |
| Resume factual consistency | Fact-check violation rate on generated documents (target 0 after validation) and an adversarial set |
| Field-mapping accuracy | Labeled fields from the mock sites and saved real-form HTML fixtures; target ≥ 95% on known fields, 100% of sensitive fields routed to a human |
| Form completion rate | E2E runs against every mock site |
| Duplicate prevention | Re-run discovery and shortlist the same job; expect 409 and a single row |
| Reliability and recovery | Kill the worker mid-run; the run resumes from its checkpoint |
| **Approval compliance** | Property test: no code path reaches submit without a valid token and matching hash; the mock sites log any submit received without an approval id, and CI fails on it |

Test layers: unit tests (pytest), integration tests (API + Postgres through
testcontainers), E2E browser tests against `mock-sites`, and frontend tests
(Vitest + Playwright). No test ever touches a real application site.

---

## 12. MVP development plan

Each milestone ends with passing tests and a demo. Nothing is marked done until
it runs end to end.

| # | Milestone | Deliverables | Done when |
|---|---|---|---|
| **M0** | Foundation | Monorepo restructure, Docker Compose (pg+pgvector, redis, minio), FastAPI skeleton, config, structlog + redaction, Alembic baseline, CI (lint, type, test), fix the `.gitignore` gaps, port existing tests | `docker compose up` gives a healthy API; tests pass |
| **M1** | Auth + Profile | Auth, profile tables, resume upload, parsing with grounding check, draft review API, profile_facts + embeddings, preferences, gap analysis | Upload a real PDF, get a validated draft, edit and confirm it |
| **M2** | Frontend shell | Next.js app, auth, layout + navigation, My Profile screen, generated API client | Complete M1 entirely through the UI |
| **M3** | Discovery | Connector framework; Greenhouse, Lever, Ashby and Adzuna connectors; manual import; dedup; Discover screen; scheduled runs | Configured boards produce deduplicated jobs; re-runs add none |
| **M4** | Matching | Requirement extraction, taxonomy, scorer + `scoring.yaml`, explanations, Recommended screen | Each job shows an explainable breakdown; eval baseline recorded |
| **M5** | Documents + Questions | Tailoring with citations, fact-check validator, cover letter, PDF/DOCX render, Resume Studio diff, Question Agent + answer bank, LangGraph prepare graph | Tailored documents pass the fact check; the adversarial set is rejected |
| **M6** | Browser Agent (mock sites) | mock-sites, browser container + noVNC live view, session manager, observe/map/resolve/act/verify, Greenhouse/Lever/Generic adapters, blocker detection, interventions, Activity screen + SSE | ≥ 95% field-mapping accuracy on the mocks; CAPTCHA mock pauses correctly |
| **M7** | Approval + Submit | Snapshots, payload hash, review screen, SubmissionGuard, submit, audit log | The approval-compliance suite passes; a submit happens only on the mock sites |
| **M8** | Tracking | State machine, tracker screen, timeline, notes, reminders, analytics, CSV, data export and deletion | All 11 success criteria demonstrated end to end on the mock sites |
| **M9** | Production readiness | Security review, rate limits, OpenTelemetry, load test for discovery, docs, runbook | Then a carefully supervised first real application, made by the user, on a supported ATS |

**Explicitly post-MVP:** a vision or screenshot fallback for the browser,
Workday/iCIMS/Taleo adapters, a browser
extension for one-click import from job boards, inbox-based status tracking,
stored site credentials, multi-tenant SaaS billing, and localization beyond
India.

### 12.1 Where the browser runs (multi-user hosting)
Because ApplyP is hosted for several users, the browser cannot be a window on one
person's machine. Each active application gets an isolated Chromium inside the
`browser` container, running headed on a virtual display (Xvfb). When the agent
pauses for a CAPTCHA, MFA or login, the user opens a **live view** of that browser in
the dashboard (noVNC over a WebSocket, proxied by the API, authorized per run, and
closed when the intervention ends) and completes the step themselves. This moves
from post-MVP into **M6**. Limits: a maximum number of concurrent browsers per user and
in total, idle sessions closed after 30 minutes, and a disposable browser profile per
application unless the user chooses to keep a site login.

---

## 13. Decisions (approved 2026-12-03)

| # | Decision | Consequence |
|---|---|---|
| 1 | Default LLM provider: **Anthropic** (`claude-opus-5-5`); **Groq** (`openai/gpt-oss-20b`) when no Anthropic key is set or it is rejected (added 2026-12-03 at the owner's request) | `app/llm/gateway.py` tries providers in that order. It switches only when a provider is unavailable, never to hide a refusal or bad output |
| 2 | **Multi-user hosted**, used by the owner and other people | See §13.1 |
| 3 | Restructure **`ai-job-application-agent/`** in place | Done in M0; prototype archived in `archive/prototype/` |
| 4 | Product name: **ApplyP** | Used throughout code, config (`APPLYP_*` env vars) and docs |

### 13.1 What multi-user hosting adds
- **Tenant isolation.** Every table holding user data carries `user_id`. Queries go
  through a repository layer that requires the current user. Cross-user access tests
  run for every endpoint (M1 onward).
- **Accounts.** Email verification, password reset, an `admin` role for operating the
  service, and account deletion that removes all of a user's data (§9.1).
- **Encryption per user.** Envelope encryption: each user gets a data key, wrapped by
  the master key from env or KMS. Deleting a user destroys their data key.
- **LLM cost control.** The service's Anthropic key pays for calls, so each user has a
  daily token and cost quota, enforced in the LLM gateway and shown in Settings.
- **Abuse limits.** Rate limits per user and per IP on the API, plus caps on discovery
  runs and concurrent browser sessions.
- **Browser hosting.** See §12.1.
- **Legal.** Personal data of Indian users falls under the Digital Personal Data
  Protection Act, 2023. Consent at sign-up, a privacy notice, data export and deletion
  are part of M1 and M8, and a review of the obligations is part of M9.
