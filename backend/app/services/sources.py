"""Configured job sources: listing, adding, editing, and syncing from config/job_sources.yaml."""

import uuid
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models.jobs import DiscoveryRun, Job, JobPosting, JobSource
from app.discovery.connectors import CONNECTORS, get_connector
from app.discovery.connectors.base import ConfigError
from app.schemas.jobs import ConnectorOut, SourceCreate, SourceOut, SourceUpdate


class SourceNotFoundError(Exception):
    pass


class DuplicateSourceError(Exception):
    pass


def list_connectors() -> list[ConnectorOut]:
    s = get_settings()
    out = []
    for c in CONNECTORS.values():
        available, note = True, None
        if c.name == "adzuna" and not (s.adzuna_app_id and s.adzuna_app_key):
            available, note = False, "Set ADZUNA_APP_ID and ADZUNA_APP_KEY to use Adzuna."
        out.append(
            ConnectorOut(
                name=c.name,
                label=c.label,
                access_method=c.access_method,
                available=available,
                note=note,
            )
        )
    return out


async def list_sources(db: AsyncSession) -> list[SourceOut]:
    open_jobs = (
        select(JobPosting.source_id, func.count(func.distinct(JobPosting.job_id)).label("n"))
        .join(Job, Job.id == JobPosting.job_id)
        .where(JobPosting.is_active.is_(True), Job.status == "open")
        .group_by(JobPosting.source_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(JobSource, func.coalesce(open_jobs.c.n, 0))
            .outerjoin(open_jobs, open_jobs.c.source_id == JobSource.id)
            .order_by(JobSource.name)
        )
    ).all()
    return [SourceOut.model_validate(src).model_copy(update={"open_jobs": n}) for src, n in rows]


async def get_source(db: AsyncSession, source_id: uuid.UUID) -> JobSource:
    source = await db.get(JobSource, source_id)
    if source is None:
        raise SourceNotFoundError
    return source


async def create_source(db: AsyncSession, body: SourceCreate) -> JobSource:
    connector = get_connector(body.connector)
    config = connector.validate_config(body.config)
    source = JobSource(
        key=connector.source_key(config),
        name=body.name,
        connector=body.connector,
        config=config,
        enabled=body.enabled,
        rate_limit_per_min=body.rate_limit_per_min,
    )
    db.add(source)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise DuplicateSourceError from exc
    return source


async def update_source(db: AsyncSession, source_id: uuid.UUID, body: SourceUpdate) -> JobSource:
    source = await get_source(db, source_id)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(source, field, value)
    await db.commit()
    return source


async def recent_runs(
    db: AsyncSession, source_id: uuid.UUID | None = None, limit: int = 50
) -> list[DiscoveryRun]:
    stmt = select(DiscoveryRun).order_by(DiscoveryRun.created_at.desc()).limit(limit)
    if source_id:
        stmt = stmt.where(DiscoveryRun.source_id == source_id)
    return list((await db.execute(stmt)).scalars().all())


# ---------- config file ----------


def default_sources_file() -> Path:
    configured = get_settings().job_sources_file
    if configured:
        return Path(configured)
    for candidate in (Path("config/job_sources.yaml"), Path("../config/job_sources.yaml")):
        if candidate.exists():
            return candidate
    return Path("config/job_sources.yaml")


def load_sources_file(path: Path) -> list[SourceCreate]:
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("sources") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ConfigError(f"{path}: expected a top-level 'sources:' list")
    out = []
    for i, entry in enumerate(entries):
        try:
            out.append(SourceCreate.model_validate(entry))
        except ValueError as exc:
            raise ConfigError(f"{path}: entry {i + 1} is invalid: {exc}") from exc
    return out


async def sync_sources(db: AsyncSession, entries: list[SourceCreate]) -> tuple[int, int]:
    """Add sources from the file that don't exist yet, and update the name and config of those
    that do. ``enabled`` is only set when a source is added, so a source switched off in the UI
    stays off. Nothing is deleted. Returns (added, updated)."""
    added = updated = 0
    for body in entries:
        connector = get_connector(body.connector)
        config = connector.validate_config(body.config)
        key = connector.source_key(config)
        existing = (
            await db.execute(select(JobSource).where(JobSource.key == key))
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                JobSource(
                    key=key,
                    name=body.name,
                    connector=body.connector,
                    config=config,
                    enabled=body.enabled,
                    rate_limit_per_min=body.rate_limit_per_min,
                )
            )
            added += 1
        elif (existing.name, existing.config, existing.rate_limit_per_min) != (
            body.name,
            config,
            body.rate_limit_per_min,
        ):
            existing.name, existing.config = body.name, config
            existing.rate_limit_per_min = body.rate_limit_per_min
            updated += 1
    await db.commit()
    return added, updated
