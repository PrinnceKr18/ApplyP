"""Searching jobs, reading one, and importing a job the user found elsewhere.

Every query is scoped: a user sees public jobs (from configured sources and job links) plus
the jobs they pasted in themselves, never another user's pasted jobs.
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models.jobs import Company, Job, JobPosting, JobSource
from app.discovery.connectors.ashby import AshbyConnector
from app.discovery.connectors.greenhouse import GreenhouseConnector
from app.discovery.connectors.lever import LeverConnector
from app.discovery.http import PoliteClient
from app.discovery.import_url import parse_job_url
from app.discovery.normalize import (
    NormalizedJob,
    employment_type_from_text,
    location_search_terms,
    remote_type_from_text,
    split_locations,
)
from app.schemas.jobs import JobDetail, JobImportRequest, JobSummary, PostingOut
from app.services.discovery import ingest, utcnow


class JobNotFoundError(Exception):
    pass


@dataclass
class SearchQuery:
    q: str | None = None
    location: str | None = None
    remote_types: list[str] | None = None
    employment_types: list[str] | None = None
    posted_within_days: int | None = None
    max_experience_years: int | None = None
    company: str | None = None
    include_closed: bool = False
    page: int = 1
    page_size: int = 20


def _visible(user_id: uuid.UUID) -> ColumnElement[bool]:
    return or_(Job.owner_user_id.is_(None), Job.owner_user_id == user_id)


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _summary(job: Job, company: str) -> JobSummary:
    return JobSummary(
        id=job.id,
        title=job.title,
        company=company,
        location_raw=job.location_raw,
        remote_type=job.remote_type,
        employment_type=job.employment_type,
        experience_min=job.experience_min,
        experience_max=job.experience_max,
        posted_at=job.posted_at,
        first_seen_at=job.first_seen_at,
        status=job.status,
        ats_type=job.ats_type,
        is_private=job.owner_user_id is not None,
    )


async def search(
    db: AsyncSession, user_id: uuid.UUID, query: SearchQuery
) -> tuple[list[JobSummary], int]:
    conds: list[ColumnElement[bool]] = [_visible(user_id)]
    rank = None
    if not query.include_closed:
        conds.append(Job.status == "open")
    if query.q:
        tsq = func.websearch_to_tsquery("english", query.q)
        conds.append(or_(Job.search_vector.op("@@")(tsq), Company.name.ilike(_like(query.q))))
        rank = func.ts_rank(Job.search_vector, tsq)
    if query.location:
        terms = location_search_terms(query.location)
        conds.append(
            or_(
                *[Job.location_raw.ilike(_like(t)) for t in terms],
                *[cast(Job.locations, Text).ilike(_like(t)) for t in terms],
            )
        )
    if query.remote_types:
        conds.append(Job.remote_type.in_(query.remote_types))
    if query.employment_types:
        conds.append(Job.employment_type.in_(query.employment_types))
    if query.posted_within_days:
        since = utcnow() - timedelta(days=query.posted_within_days)
        conds.append(func.coalesce(Job.posted_at, Job.first_seen_at) >= since)
    if query.max_experience_years is not None:
        conds.append(
            or_(Job.experience_min.is_(None), Job.experience_min <= query.max_experience_years)
        )
    if query.company:
        conds.append(Company.name.ilike(_like(query.company)))

    base = select(Job, Company.name).join(Company, Company.id == Job.company_id).where(*conds)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    order = [func.coalesce(Job.posted_at, Job.first_seen_at).desc(), Job.id]
    if rank is not None:
        order.insert(0, rank.desc())
    rows = (
        await db.execute(
            base.order_by(*order).offset((query.page - 1) * query.page_size).limit(query.page_size)
        )
    ).all()
    return [_summary(job, company) for job, company in rows], total


async def get_job(db: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID) -> JobDetail:
    row = (
        await db.execute(
            select(Job, Company.name)
            .join(Company, Company.id == Job.company_id)
            .where(Job.id == job_id, _visible(user_id))
        )
    ).first()
    if row is None:
        raise JobNotFoundError
    job, company = row
    postings = (
        await db.execute(
            select(JobPosting, JobSource.name)
            .outerjoin(JobSource, JobSource.id == JobPosting.source_id)
            .where(JobPosting.job_id == job.id)
            .order_by(JobPosting.first_seen_at)
        )
    ).all()
    return JobDetail(
        **_summary(job, company).model_dump(),
        locations=job.locations,
        description_html=job.description_html,
        description_text=job.description_text,
        apply_url=job.apply_url,
        last_seen_at=job.last_seen_at,
        postings=[
            PostingOut(
                connector=p.connector,
                source_name=name,
                source_url=p.source_url,
                apply_url=p.apply_url,
                is_active=p.is_active,
                first_seen_at=p.first_seen_at,
                last_seen_at=p.last_seen_at,
            )
            for p, name in postings
        ],
    )


async def import_job(
    db: AsyncSession, user_id: uuid.UUID, req: JobImportRequest, client: PoliteClient
) -> tuple[uuid.UUID, bool]:
    """Returns (job id, created). Raises ImportUrlError for links ApplyP won't open."""
    if req.url:
        ref = parse_job_url(req.url)
        if ref.connector == "greenhouse":
            nj = await GreenhouseConnector().fetch_one(client, ref.board, ref.job_id)
        elif ref.connector == "lever":
            nj = await LeverConnector().fetch_one(client, ref.board, ref.job_id, ref.region)
        else:
            nj = await AshbyConnector().fetch_one(client, ref.board, ref.job_id)
        # A job on a public board is public information: it joins the shared catalogue.
        counts, outcomes = await ingest(db, [nj])
    else:
        assert req.title and req.company and req.description  # checked by the schema
        text = "\n".join(line.rstrip() for line in req.description.replace("\r", "").split("\n"))
        apply = str(req.apply_url) if req.apply_url else None
        manual_id = str(uuid.uuid4())
        nj = NormalizedJob(
            connector="manual",
            source_job_id=manual_id,
            company_name=req.company,
            title=req.title,
            source_url=apply or f"manual:{manual_id}",
            apply_url=apply,
            location_raw=req.location,
            locations=split_locations(req.location),
            remote_type=remote_type_from_text(req.location, req.title),
            employment_type=employment_type_from_text(req.title)
            if "intern" in req.title.lower()
            else "unknown",
            description_html=None,
            description_text=text.strip(),
            posted_at=None,
        )
        # Pasted jobs stay private to the user who pasted them.
        counts, outcomes = await ingest(db, [nj], owner_user_id=user_id)
    await db.commit()
    return outcomes[0].job_id, counts.created == 1


async def summary_for(db: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID) -> JobSummary:
    row = (
        await db.execute(
            select(Job, Company.name)
            .join(Company, Company.id == Job.company_id)
            .where(Job.id == job_id, _visible(user_id))
        )
    ).first()
    if row is None:
        raise JobNotFoundError
    return _summary(row[0], row[1])
