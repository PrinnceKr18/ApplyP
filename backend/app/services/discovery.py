"""Discovery runs: fetch a source, store its postings without duplicates, close what vanished.

Deduplication, in order:
1. the same posting (connector + its id) is updated in place;
2. a new posting whose fingerprint (company | title | first location) matches an existing job
   becomes another posting of that job;
3. otherwise a new job is created.
Matching near-duplicates by embedding comes with embeddings in M4.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import and_, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models.jobs import Company, DiscoveryRun, Job, JobPosting, JobSource
from app.discovery.connectors import ConfigError, ConnectorUnavailableError, get_connector
from app.discovery.http import FetchError, PoliteClient
from app.discovery.normalize import NormalizedJob, normalize_company, normalize_title

log = get_logger(__name__)

STALE_RUN_AFTER = timedelta(hours=1)
ClientFactory = Callable[[float], PoliteClient]


class RunInProgressError(Exception):
    pass


@dataclass
class IngestCounts:
    created: int = 0
    merged: int = 0
    updated: int = 0
    unchanged: int = 0


@dataclass
class IngestOutcome:
    job_id: uuid.UUID
    kind: str  # created | merged | updated | unchanged


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---------- storing postings ----------


async def _company_id(db: AsyncSession, name: str, ats_type: str | None) -> uuid.UUID:
    stmt = (
        insert(Company)
        .values(
            id=uuid.uuid4(), name=name, normalized_name=normalize_company(name), ats_type=ats_type
        )
        .on_conflict_do_update(index_elements=["normalized_name"], set_={"name": Company.name})
        .returning(Company.id)
    )
    return (await db.execute(stmt)).scalar_one()


def _apply_content(job: Job, nj: NormalizedJob) -> None:
    if (job.title, job.description_text) != (nj.title, nj.description_text):
        job.embedding = None  # re-embedded by the worker
    job.title = nj.title
    job.normalized_title = normalize_title(nj.title)
    job.location_raw = nj.location_raw
    job.locations = nj.locations
    job.remote_type = nj.remote_type
    job.employment_type = nj.employment_type
    job.experience_min, job.experience_max = nj.experience_min, nj.experience_max
    job.description_html = nj.description_html
    job.description_text = nj.description_text
    job.apply_url = nj.apply_url
    job.posted_at = nj.posted_at or job.posted_at


async def _ingest_one(
    db: AsyncSession,
    nj: NormalizedJob,
    *,
    source_id: uuid.UUID | None,
    owner_user_id: uuid.UUID | None,
    now: datetime,
) -> IngestOutcome:
    posting = (
        await db.execute(
            select(JobPosting)
            .where(
                JobPosting.connector == nj.connector,
                JobPosting.source_job_id == nj.source_job_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()

    if posting is not None:
        job = await db.get_one(Job, posting.job_id, with_for_update=True)
        kind = "unchanged"
        if posting.content_hash != nj.content_hash:
            _apply_content(job, nj)
            posting.content_hash = nj.content_hash
            posting.source_url, posting.apply_url, posting.raw = nj.source_url, nj.apply_url, nj.raw
            kind = "updated"
        if job.status != "open" or not posting.is_active:
            kind = "updated"
        posting.is_active, posting.last_seen_at = True, now
        posting.source_id = source_id or posting.source_id
        job.status, job.last_seen_at = "open", now
        return IngestOutcome(job.id, kind)

    owner_clause = (
        Job.owner_user_id.is_(None) if owner_user_id is None else Job.owner_user_id == owner_user_id
    )
    job_or_none = (
        await db.execute(
            select(Job).where(Job.fingerprint == nj.fingerprint, owner_clause).with_for_update()
        )
    ).scalar_one_or_none()
    if job_or_none is not None:
        job, kind = job_or_none, "merged"
        job.status, job.last_seen_at = "open", now
    else:
        kind = "created"
        job = Job(
            id=uuid.uuid4(),
            company_id=await _company_id(db, nj.company_name, nj.connector),
            owner_user_id=owner_user_id,
            ats_type=nj.connector,
            fingerprint=nj.fingerprint,
            first_seen_at=now,
            last_seen_at=now,
            status="open",
        )
        _apply_content(job, nj)
        db.add(job)
    db.add(
        JobPosting(
            job_id=job.id,
            source_id=source_id,
            connector=nj.connector,
            source_job_id=nj.source_job_id,
            source_url=nj.source_url,
            apply_url=nj.apply_url,
            content_hash=nj.content_hash,
            raw=nj.raw,
            is_active=True,
            first_seen_at=now,
            last_seen_at=now,
        )
    )
    await db.flush()
    return IngestOutcome(job.id, kind)


async def ingest(
    db: AsyncSession,
    jobs: list[NormalizedJob],
    *,
    source_id: uuid.UUID | None = None,
    owner_user_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> tuple[IngestCounts, list[IngestOutcome]]:
    """Store postings. The caller commits. Each posting is retried once if a concurrent run
    inserted the same posting or job first."""
    now = now or utcnow()
    counts, outcomes, seen = IngestCounts(), [], set()
    for nj in jobs:
        if (nj.connector, nj.source_job_id) in seen:
            continue
        seen.add((nj.connector, nj.source_job_id))
        for attempt in (1, 2):
            try:
                async with db.begin_nested():
                    outcome = await _ingest_one(
                        db, nj, source_id=source_id, owner_user_id=owner_user_id, now=now
                    )
                break
            except IntegrityError:
                if attempt == 2:
                    raise
        setattr(counts, outcome.kind, getattr(counts, outcome.kind) + 1)
        outcomes.append(outcome)
    return counts, outcomes


async def close_unseen(db: AsyncSession, source_id: uuid.UUID, run_started: datetime) -> int:
    """Deactivate this source's postings it no longer lists; close jobs left with none."""
    job_ids = (
        (
            await db.execute(
                update(JobPosting)
                .where(
                    JobPosting.source_id == source_id,
                    JobPosting.is_active.is_(True),
                    JobPosting.last_seen_at < run_started,
                )
                .values(is_active=False)
                .returning(JobPosting.job_id)
            )
        )
        .scalars()
        .all()
    )
    if not job_ids:
        return 0
    still_listed = exists().where(and_(JobPosting.job_id == Job.id, JobPosting.is_active.is_(True)))
    closed = (
        (
            await db.execute(
                update(Job)
                .where(Job.id.in_(set(job_ids)), Job.status == "open", ~still_listed)
                .values(status="closed")
                .returning(Job.id)
            )
        )
        .scalars()
        .all()
    )
    return len(closed)


# ---------- runs ----------


async def start_run(
    db: AsyncSession, source: JobSource, *, trigger: str, user_id: uuid.UUID | None = None
) -> DiscoveryRun:
    run = DiscoveryRun(source_id=source.id, trigger=trigger, requested_by=user_id, status="queued")
    db.add(run)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise RunInProgressError from exc
    return run


def default_client_factory(redis: Redis) -> ClientFactory:
    return lambda interval: PoliteClient(redis, min_interval_s=interval)


async def execute_run(db: AsyncSession, run_id: uuid.UUID, make_client: ClientFactory) -> None:
    run = await db.get(DiscoveryRun, run_id)
    if run is None or run.status != "queued":
        return
    source = await db.get_one(JobSource, run.source_id)
    started = utcnow()
    run.status, run.started_at = "running", started
    await db.commit()

    error: str | None = None
    try:
        connector = get_connector(source.connector)
        config = connector.validate_config(source.config)
        async with make_client(60.0 / max(1, source.rate_limit_per_min)) as client:
            result = await connector.fetch(client, config, config.get("company"))
    except (ConfigError, ConnectorUnavailableError, FetchError, ValueError) as exc:
        error = str(exc)[:500]
    except Exception:
        log.exception("discovery.run.crashed", run_id=str(run_id), source=source.key)
        error = "Unexpected error while fetching. See the worker log."

    if error is None:
        try:
            counts, _ = await ingest(db, result.jobs, source_id=source.id)
            run.fetched, run.skipped = len(result.jobs), result.skipped
            run.created, run.merged, run.updated = counts.created, counts.merged, counts.updated
            active = await db.scalar(
                select(func.count())
                .select_from(JobPosting)
                .where(JobPosting.source_id == source.id, JobPosting.is_active.is_(True))
            )
            if not result.jobs and active:
                # An empty answer from a board that had jobs is more likely an outage than
                # every job closing at once: keep them open.
                run.error = "The source returned no jobs; existing jobs were left open."
            else:
                run.closed = await close_unseen(db, source.id, started)
        except Exception:
            await db.rollback()
            log.exception("discovery.run.ingest_failed", run_id=str(run_id), source=source.key)
            error = "Could not save the fetched jobs. See the worker log."
            run = await db.get_one(DiscoveryRun, run_id)
            source = await db.get_one(JobSource, run.source_id)

    finished = utcnow()
    run.status = "failed" if error else "succeeded"
    run.error = error or run.error
    run.finished_at = finished
    source.last_run_at, source.last_status, source.last_error = finished, run.status, error
    await db.commit()
    log.info(
        "discovery.run.finished",
        run_id=str(run_id),
        source=source.key,
        status=run.status,
        fetched=run.fetched,
        created=run.created,
        merged=run.merged,
        updated=run.updated,
        closed=run.closed,
    )


async def schedule_due(db: AsyncSession, now: datetime | None = None) -> list[uuid.UUID]:
    """Fail runs that never finished, then queue a run for every enabled source that is due."""
    now = now or utcnow()
    await db.execute(
        update(DiscoveryRun)
        .where(
            DiscoveryRun.status.in_(("queued", "running")),
            DiscoveryRun.created_at < now - STALE_RUN_AFTER,
        )
        .values(status="failed", finished_at=now, error="The run did not finish in time.")
    )
    await db.commit()
    due_before = now - timedelta(hours=get_settings().discovery_interval_hours)
    active = exists().where(
        and_(
            DiscoveryRun.source_id == JobSource.id,
            DiscoveryRun.status.in_(("queued", "running")),
        )
    )
    sources = (
        (
            await db.execute(
                select(JobSource).where(
                    JobSource.enabled.is_(True),
                    (JobSource.last_run_at.is_(None)) | (JobSource.last_run_at < due_before),
                    ~active,
                )
            )
        )
        .scalars()
        .all()
    )
    run_ids = []
    for source in sources:
        try:
            run_ids.append((await start_run(db, source, trigger="schedule")).id)
        except RunInProgressError:
            continue
    return run_ids
