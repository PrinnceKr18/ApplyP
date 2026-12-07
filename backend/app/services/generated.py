"""Generating, reviewing, approving and rendering tailored resumes and cover letters."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models.generated import GeneratedDocument
from app.db.models.jobs import Job
from app.db.models.profile import ProfileFact
from app.db.models.user import User
from app.documents import cover_letter as letters
from app.documents.factcheck import Context, Fact
from app.documents.render import Header, render
from app.documents.tailor import Inputs, TailoredSections, build_inputs, tailor
from app.llm.base import LLMError
from app.llm.gateway import LLMGateway
from app.matching.taxonomy import get_taxonomy
from app.schemas.generated import CitedFact, GeneratedDetail, GeneratedSummary
from app.schemas.profile import CandidateProfile
from app.services import audit
from app.services import matching as matching_service
from app.services.profile import get_profile

log = get_logger(__name__)


class DocumentNotFoundError(Exception):
    pass


class NotApprovableError(Exception):
    pass


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---------- creating ----------


async def create(
    db: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID, kind: str
) -> GeneratedDocument:
    """Queue a document. Raises JobNotFoundError or NoProfileError."""
    job, company = await matching_service.visible_job(db, user_id, job_id)
    _, revision = await matching_service.load_profile(db, user_id)
    doc = GeneratedDocument(
        user_id=user_id,
        job_id=job.id,
        kind=kind,
        status="queued",
        profile_revision=revision,
        job_title=job.title[:300],
        company=company[:300],
        report={},
    )
    db.add(doc)
    await db.flush()
    await audit.record(
        db,
        action="document.requested",
        user_id=user_id,
        entity_type="generated_document",
        entity_id=str(doc.id),
        details={"kind": kind, "job_id": str(job.id)},
    )
    await db.commit()
    return doc


def facts_of(rows: list[ProfileFact]) -> list[Fact]:
    return [
        Fact(
            str(r.id),
            r.kind,
            str(r.owner_id) if r.owner_id else None,
            r.text,
            dict(r.structured or {}),
        )
        for r in rows
    ]


async def load_facts(db: AsyncSession, user_id: uuid.UUID) -> list[Fact]:
    rows = (
        await db.execute(
            select(ProfileFact)
            .where(ProfileFact.user_id == user_id)
            .order_by(ProfileFact.kind, ProfileFact.owner_id, ProfileFact.ordinal)
        )
    ).scalars()
    return facts_of(list(rows))


def _line(line: Any) -> dict[str, Any]:
    return {"text": line.text, "fact_ids": list(line.fact_ids)}


def assemble_resume(
    profile: CandidateProfile, s: TailoredSections, facts: list[Fact]
) -> dict[str, Any]:
    """The tailored lines with titles, organizations, dates, education and certifications
    copied from the profile (never written by the LLM)."""
    exp_by_id = {str(e.id): e for e in profile.experience}
    proj_by_id = {str(p.id): p for p in profile.projects}
    ach_fact = {f.owner_id: f.id for f in facts if f.kind == "achievement"}
    return {
        "summary": [_line(x) for x in s.summary],
        "skills": s.skills,
        "experience": [
            {
                "entry_id": eid,
                "role": exp_by_id[eid].role,
                "organization": exp_by_id[eid].organization,
                "employment_type": exp_by_id[eid].employment_type,
                "start_date": exp_by_id[eid].start_date,
                "end_date": exp_by_id[eid].end_date,
                "lines": [_line(x) for x in lines],
            }
            for eid, lines in s.experience
            if eid in exp_by_id
        ],
        "projects": [
            {
                "entry_id": pid,
                "name": proj_by_id[pid].name,
                "technologies": proj_by_id[pid].technologies,
                "repository_url": proj_by_id[pid].repository_url,
                "demo_url": proj_by_id[pid].demo_url,
                "lines": [_line(x) for x in lines],
            }
            for pid, lines in s.projects
            if pid in proj_by_id
        ],
        "education": [
            {
                "degree": e.degree,
                "branch": e.branch,
                "institution": e.institution,
                "graduation_year": e.graduation_year,
                "cgpa": e.cgpa,
            }
            for e in profile.education
        ],
        "certifications": [
            {"name": c.name, "issuer": c.issuer, "year": c.year} for c in profile.certifications
        ],
        "achievements": [
            {"text": a.description, "year": a.year, "fact_ids": [ach_fact.get(str(a.id))]}
            for a in profile.achievements
            if ach_fact.get(str(a.id))
        ],
    }


def original_sections(inputs: Inputs) -> TailoredSections:
    """The profile's own lines in profile order, for the side-by-side comparison."""
    from app.documents.tailor import Line

    def entries(kind: str) -> list[tuple[str, list[Line]]]:
        return [
            (e.id, [Line(f.text, [f.id]) for f in e.facts])
            for e in inputs.entries
            if e.kind == kind and e.facts
        ]

    summary = [Line(f.text, [f.id]) for f in inputs.facts.values() if f.kind == "summary"]
    return TailoredSections(summary, inputs.skills, entries("experience"), entries("project"))


async def _profile(db: AsyncSession, user_id: uuid.UUID) -> tuple[CandidateProfile, int]:
    return await matching_service.load_profile(db, user_id)


async def generate(db: AsyncSession, doc_id: uuid.UUID, gateway: LLMGateway | None) -> None:
    """Fill in a queued document (runs in the worker)."""
    doc = await db.get(GeneratedDocument, doc_id)
    if doc is None or doc.status not in ("queued", "generating"):
        return
    doc.status = "generating"
    await db.commit()
    try:
        await _generate(db, doc, gateway)
    except Exception as exc:  # recorded on the document; the user sees the message
        log.exception("documents.generate.failed", document_id=str(doc_id))
        await db.rollback()
        doc = await db.get(GeneratedDocument, doc_id)
        if doc is not None:
            doc.status = "failed"
            doc.error = (
                str(exc)
                if isinstance(exc, _UserFacingError)
                else "Something went wrong while writing this document. Try again."
            )
            await db.commit()
        return
    await db.commit()


class _UserFacingError(Exception):
    pass


async def _generate(db: AsyncSession, doc: GeneratedDocument, gateway: LLMGateway | None) -> None:
    if doc.job_id is None:
        raise _UserFacingError("The job was removed.")
    job = await db.get(Job, doc.job_id)
    if job is None:
        raise _UserFacingError("The job was removed.")
    try:
        profile, revision = await _profile(db, doc.user_id)
    except matching_service.NoProfileError as exc:
        raise _UserFacingError("Create your profile first.") from exc
    facts = await load_facts(db, doc.user_id)
    taxonomy = get_taxonomy()
    inputs = build_inputs(profile, facts)
    ctx = Context(
        facts=inputs.facts,
        taxonomy=taxonomy,
        job_text=job.description_text,
        allowed_names=f"{doc.job_title}\n{doc.company}" if doc.kind == "cover_letter" else "",
    )
    doc.profile_revision = revision

    if doc.kind == "resume":
        req, _ = await matching_service.ensure_requirements(db, job, doc.company, gateway, taxonomy)
        sections, report = await tailor(
            gateway,
            inputs,
            ctx,
            job_title=doc.job_title,
            company=doc.company,
            job_skills=[*req.required_skills, *req.preferred_skills],
        )
        doc.content = assemble_resume(profile, sections, facts)
        doc.report = report.as_json()
    else:
        if gateway is None:
            raise _UserFacingError(
                "Cover letters need an AI provider. Set ANTHROPIC_API_KEY or GROQ_API_KEY."
            )
        try:
            paragraphs, report = await letters.write(
                gateway, inputs, ctx, doc.job_title, doc.company
            )
        except LLMError as exc:
            raise _UserFacingError(f"The AI couldn't write this letter: {exc}") from exc
        if not paragraphs:
            doc.report = report.as_json()
            raise _UserFacingError(
                "No sentence the AI wrote passed the fact check. See what was removed, add more "
                "detail to your profile, and try again."
            )
        body = [
            [{"text": s.text, "fact_ids": s.fact_ids, "job_quote": s.job_quote} for s in p]
            for p in paragraphs
        ]
        opening: dict[str, Any] = {
            "text": letters.opening(doc.job_title, doc.company),
            "fact_ids": [],
            "job_quote": None,
            "kind": "job",
        }
        doc.content = {
            "greeting": f"Dear Hiring Team at {doc.company},",
            "paragraphs": [[opening], *body],
            "closing": "Sincerely,",
        }
        doc.report = report.as_json()
    doc.status = "draft"
    doc.error = None


# ---------- reading ----------


# A document still queued or being written after this long was lost (e.g. the worker stopped).
STALE_AFTER = timedelta(minutes=15)


def summary(doc: GeneratedDocument) -> GeneratedSummary:
    status, error = doc.status, doc.error
    if status in ("queued", "generating") and utcnow() - doc.updated_at > STALE_AFTER:
        status, error = "failed", "This took too long and was stopped. Write a new version."
    return GeneratedSummary(
        id=doc.id,
        job_id=doc.job_id,
        kind=doc.kind,
        status=status,
        job_title=doc.job_title,
        company=doc.company,
        created_at=doc.created_at,
        approved_at=doc.approved_at,
        mode=(doc.report or {}).get("mode"),
        error=error,
    )


def cited_ids(content: dict[str, Any] | None) -> list[str]:
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for fid in node.get("fact_ids") or []:
                if fid and fid not in out:
                    out.append(fid)
            for v in node.values():
                if isinstance(v, (list, dict)):
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(content)
    return out


async def _own(db: AsyncSession, user_id: uuid.UUID, doc_id: uuid.UUID) -> GeneratedDocument:
    doc = await db.get(GeneratedDocument, doc_id)
    if doc is None or doc.user_id != user_id:
        raise DocumentNotFoundError
    return doc


async def list_documents(
    db: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID | None
) -> list[GeneratedSummary]:
    q = select(GeneratedDocument).where(GeneratedDocument.user_id == user_id)
    if job_id is not None:
        q = q.where(GeneratedDocument.job_id == job_id)
    rows = (await db.execute(q.order_by(GeneratedDocument.created_at.desc()).limit(200))).scalars()
    return [summary(d) for d in rows]


async def detail(db: AsyncSession, user_id: uuid.UUID, doc_id: uuid.UUID) -> GeneratedDetail:
    doc = await _own(db, user_id, doc_id)
    facts = await load_facts(db, user_id)
    by_id = {f.id: f for f in facts}
    ids = cited_ids(doc.content)
    original = None
    profile_changed = False
    try:
        profile, revision = await _profile(db, user_id)
        profile_changed = revision != doc.profile_revision
        if doc.kind == "resume":
            inputs = build_inputs(profile, facts)
            original = assemble_resume(profile, original_sections(inputs), facts)
            ids += [i for i in cited_ids(original) if i not in ids]
    except matching_service.NoProfileError:
        profile_changed = True
    return GeneratedDetail(
        **summary(doc).model_dump(),
        content=doc.content,
        original=original,
        citations={
            i: CitedFact(id=i, text=by_id[i].text, kind=by_id[i].kind) for i in ids if i in by_id
        },
        missing_facts=[i for i in cited_ids(doc.content) if i not in by_id],
        report=doc.report or {},
        profile_changed=profile_changed,
    )


# ---------- approving, deleting, rendering ----------


async def approve(db: AsyncSession, user_id: uuid.UUID, doc_id: uuid.UUID) -> GeneratedDetail:
    doc = await _own(db, user_id, doc_id)
    if doc.status != "draft":
        raise NotApprovableError("Only a finished draft can be approved.")
    facts = {f.id for f in await load_facts(db, user_id)}
    if any(i not in facts for i in cited_ids(doc.content)):
        raise NotApprovableError(
            "Your profile changed and some lines cite facts that are gone. Regenerate it."
        )
    doc.status = "approved"
    doc.approved_at = utcnow()
    await audit.record(
        db,
        action="document.approved",
        user_id=user_id,
        entity_type="generated_document",
        entity_id=str(doc.id),
        details={"kind": doc.kind, "job_id": str(doc.job_id)},
    )
    await db.commit()
    return await detail(db, user_id, doc_id)


async def delete(db: AsyncSession, user_id: uuid.UUID, doc_id: uuid.UUID) -> None:
    doc = await _own(db, user_id, doc_id)
    await db.delete(doc)
    await db.commit()


async def render_file(
    db: AsyncSession, user: User, doc_id: uuid.UUID, fmt: str
) -> tuple[bytes, str]:
    """(file bytes, file name). Only approved documents can be downloaded."""
    doc = await _own(db, user.id, doc_id)
    if doc.status != "approved" or doc.content is None:
        raise NotApprovableError("Approve the document before downloading it.")
    profile = await get_profile(db, user)
    if profile is None:
        raise NotApprovableError("Create your profile first.")
    p = profile.profile.personal
    header = Header(
        name=p.full_name or "Your Name",
        email=p.email,
        phone=p.phone,
        location=p.current_location,
        links=tuple(x for x in (p.linkedin_url, p.github_url, p.portfolio_url) if x),
    )
    label = "Resume" if doc.kind == "resume" else "Cover Letter"
    title = f"{label} - {doc.job_title} - {doc.company}"
    data = render(doc.kind, doc.content, header, fmt, title)
    safe = "".join(c if c.isalnum() else "_" for c in f"{label} {doc.company}")[:60]
    return data, f"{safe}.{fmt}"
