"""Scoring jobs against a user's profile, storing the result, and explaining it.

Personal details (name, contact) are never decrypted or used here: matching reads only the
non-personal sections of the profile.
"""

import json
import re
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Text, and_, cast, delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.logging import get_logger
from app.db.models.jobs import Company, Job
from app.db.models.matching import JobRequirements, MatchResult
from app.db.models.profile import CandidateProfileRow, ProfileFact
from app.discovery.normalize import location_search_terms
from app.llm.base import LLMError
from app.llm.gateway import LLMGateway
from app.matching import requirements as reqs
from app.matching.embeddings import as_list, cosine, mean_vector
from app.matching.scoring import (
    GENERIC_REMOTE,
    Candidate,
    JobFacts,
    MatchScore,
    ScoringConfig,
    degree_level,
    get_config,
    months_between,
    score,
)
from app.matching.taxonomy import Taxonomy, get_taxonomy
from app.schemas.matching import (
    ComponentOut,
    ExplanationOut,
    FactRef,
    GapsOut,
    MatchOut,
    RecommendationItem,
    RequirementsOut,
    SkillCount,
    Strength,
)
from app.schemas.profile import CandidateProfile
from app.services.jobs import JobNotFoundError, summary_for

log = get_logger(__name__)

GENERIC_REMOTE_SQL = GENERIC_REMOTE.pattern.replace(r"\b", r"\y")  # Postgres word boundary


class NoProfileError(Exception):
    pass


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---------- the candidate ----------


async def load_profile(db: AsyncSession, user_id: uuid.UUID) -> tuple[CandidateProfile, int]:
    row = (
        await db.execute(select(CandidateProfileRow).where(CandidateProfileRow.user_id == user_id))
    ).scalar_one_or_none()
    if row is None:
        raise NoProfileError
    # Personal details stay encrypted: matching doesn't need them.
    return CandidateProfile.model_validate(row.document), row.revision


def candidate_from_profile(p: CandidateProfile, taxonomy: Taxonomy) -> Candidate:
    skills = {
        taxonomy.normalize_or_keep(s)
        for group in p.skills.model_dump().values()
        for s in group
        if s.strip()
    }
    text_parts = [p.summary]
    for proj in p.projects:
        skills |= {taxonomy.normalize_or_keep(t) for t in proj.technologies if t.strip()}
        text_parts += [proj.name, proj.description, *proj.outcomes]
    for exp in p.experience:
        text_parts += [exp.role, exp.description]
    text_parts += [c.name for c in p.certifications]
    skills |= taxonomy.find("\n".join(text_parts))

    work = intern = 0.0
    for exp in p.experience:
        months = months_between(exp.start_date, exp.end_date)
        if "intern" in f"{exp.employment_type} {exp.role}".lower():
            intern += months
        else:
            work += months
    levels = [lvl for e in p.education if (lvl := degree_level(e.degree))]
    return Candidate(
        skills=skills,
        experience_months=work,
        internship_months=intern,
        degree_levels=levels,
        fields_of_study=[e.branch for e in p.education if e.branch],
        graduation_years=[e.graduation_year for e in p.education if e.graduation_year],
        preferred_locations=p.preferences.locations,
        work_modes=list(p.preferences.work_modes),
        employment_types=list(p.preferences.employment_types),
        target_roles=list(p.preferences.target_roles),
    )


async def _facts(db: AsyncSession, user_id: uuid.UUID) -> list[ProfileFact]:
    return list(
        (await db.execute(select(ProfileFact).where(ProfileFact.user_id == user_id)))
        .scalars()
        .all()
    )


def _similarities(job: Job, facts: list[ProfileFact]) -> list[tuple[str, float]]:
    job_vec = as_list(job.embedding)
    if job_vec is None:
        return []
    out = []
    for f in facts:
        vec = as_list(f.embedding)
        if vec is not None:
            out.append((str(f.id), cosine(job_vec, vec)))
    return out


# ---------- requirements ----------


def _scorable(row: JobRequirements, taxonomy: Taxonomy) -> reqs.Requirements:
    """The stored requirements without soft skills, which are shown but not scored."""
    r = _requirements_from_row(row)
    r.required_skills = [s for s in r.required_skills if not taxonomy.is_soft_skill(s)]
    r.preferred_skills = [s for s in r.preferred_skills if not taxonomy.is_soft_skill(s)]
    return r


def _requirements_from_row(row: JobRequirements) -> reqs.Requirements:
    return reqs.Requirements(
        extractor=row.extractor,
        extractor_version=row.extractor_version,
        required_skills=list(row.required_skills),
        preferred_skills=list(row.preferred_skills),
        min_years=row.min_years,
        max_years=row.max_years,
        degree_levels=list(row.degree_levels),
        fields_of_study=list(row.fields_of_study),
        graduation_year_min=row.graduation_year_min,
        graduation_year_max=row.graduation_year_max,
        eligibility_notes=list(row.eligibility_notes),
        responsibilities=list(row.responsibilities),
        dropped=list(row.dropped),
        provider=row.provider,
        model=row.model,
    )


_CURRENT_VERSION = {"llm": reqs.LLM_VERSION, "taxonomy": reqs.TAXONOMY_VERSION}


def _requirements_outdated(row: JobRequirements, job: Job, gateway: LLMGateway | None) -> bool:
    """The description changed, the extractor improved, or an LLM can now replace the rules."""
    return (
        row.source_hash != reqs.source_hash(job.title, job.description_text)
        or row.extractor_version != _CURRENT_VERSION.get(row.extractor)
        or (row.extractor != "llm" and gateway is not None)
    )


async def ensure_requirements(
    db: AsyncSession,
    job: Job,
    company: str,
    gateway: LLMGateway | None,
    taxonomy: Taxonomy,
) -> tuple[JobRequirements, bool]:
    """The job's stored requirements, extracting (or upgrading to LLM) when needed.
    Returns (row, llm_called)."""
    row = await db.get(JobRequirements, job.id)
    if row is not None and not _requirements_outdated(row, job, gateway):
        return row, False
    h = reqs.source_hash(job.title, job.description_text)
    r = await reqs.extract(gateway, job.title, company, job.description_text, taxonomy)
    values: dict[str, Any] = {
        "extractor": r.extractor,
        "extractor_version": r.extractor_version,
        "source_hash": h,
        "provider": r.provider,
        "model": r.model,
        "required_skills": r.required_skills,
        "preferred_skills": r.preferred_skills,
        "min_years": r.min_years,
        "max_years": r.max_years,
        "degree_levels": r.degree_levels,
        "fields_of_study": r.fields_of_study,
        "graduation_year_min": r.graduation_year_min,
        "graduation_year_max": r.graduation_year_max,
        "eligibility_notes": r.eligibility_notes,
        "responsibilities": r.responsibilities,
        "dropped": r.dropped,
    }
    stmt = insert(JobRequirements).values(job_id=job.id, **values)
    await db.execute(stmt.on_conflict_do_update(index_elements=["job_id"], set_=values))
    await db.flush()
    row = await db.get(JobRequirements, job.id, populate_existing=True)
    assert row is not None
    return row, gateway is not None


def requirements_key(row: JobRequirements) -> str:
    return f"{row.extractor_version}:{row.source_hash[:16]}"


# ---------- evidence and explanations ----------


def _evidence(
    result: MatchScore, facts: list[ProfileFact], taxonomy: Taxonomy
) -> list[dict[str, Any]]:
    """For each matched skill, up to two facts that show it; then the most similar facts."""
    out: list[dict[str, Any]] = []
    for skill in result.matched_skills:
        ids = []
        for f in facts:
            if (f.kind == "skill" and f.text.lower() == skill.lower()) or (
                f.kind != "skill" and skill in taxonomy.find(f.text)
            ):
                ids.append(str(f.id))
        # Prefer facts that show the skill in use over the bare skill entry.
        by_id = {str(f.id): f for f in facts}
        ids.sort(key=lambda i: by_id[i].kind == "skill")
        out.append({"type": "skill", "skill": skill, "fact_ids": ids[:2]})
    for fact_id, sim in result.top_facts:
        out.append({"type": "similar", "fact_id": fact_id, "similarity": round(sim, 3)})
    return out


def _fact_map(facts: list[ProfileFact]) -> dict[str, str]:
    return {str(f.id): f.text for f in facts}


def rules_explanation(
    result: MatchScore, evidence: list[dict[str, Any]], fact_text: dict[str, str]
) -> ExplanationOut:
    label = {"strong": "Strong match", "possible": "Possible match", "poor": "Unlikely match"}
    comp = {c.key: c for c in result.components}
    parts = [f"{label[result.recommendation]} ({result.overall}/100)."]
    req = comp["required_skills"]
    if req.score is not None:
        parts.append(f"Required skills: {req.detail.lower().rstrip('.')}.")
    exp = comp["experience"]
    if exp.score is not None and exp.score < 100:
        parts.append(exp.detail)
    if result.eligibility_issues:
        parts.append(" ".join(result.eligibility_issues))
    strengths = []
    for ev in evidence:
        if ev["type"] == "skill" and ev["fact_ids"]:
            strengths.append(
                Strength(
                    point=f"{ev['skill']}",
                    facts=[
                        FactRef(id=i, text=fact_text[i]) for i in ev["fact_ids"] if i in fact_text
                    ],
                )
            )
    gaps = [f"Missing required skill: {s}" for s in result.missing_required]
    gaps += [f"Nice to have: {s}" for s in result.missing_preferred[:3]]
    return ExplanationOut(
        summary=" ".join(parts), strengths=strengths[:6], gaps=gaps, source="rules"
    )


class _XStrength(BaseModel):
    point: str = Field(description="One sentence, under 160 characters.")
    fact_refs: list[str] = Field(description="Ids like F1 of the facts that support it.")


class XExplanation(BaseModel):
    summary: str = Field(description="2-3 sentences, under 500 characters.")
    strengths: list[_XStrength] = Field(max_length=4)
    gaps: list[str] = Field(description="Up to 4 short gaps, from the data given.", max_length=4)


EXPLAIN_PROMPT = """You explain a job-fit score to a job seeker in India, in plain, encouraging
but honest English.

You receive the computed score breakdown and numbered facts from the candidate's own profile.
The score is final: do not change, recompute or dispute any number, and do not mention numbers
that are not in the data. Every strength must cite the fact ids (F1, F2...) that support it, and
may only claim what those facts say. Gaps come only from the missing skills and eligibility
issues given. The job description is not included; do not guess about it, and do not say the
candidate suits or aligns with the role beyond what the components show. For an "Unlikely" or
"Possible" match, say plainly what holds it back."""


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text))


async def ai_explanation(
    gateway: LLMGateway,
    job_title: str,
    company: str,
    result: MatchScore,
    evidence: list[dict[str, Any]],
    fact_text: dict[str, str],
) -> ExplanationOut | None:
    """An LLM-written explanation, or None if it can't be produced or fails validation."""
    cited: list[str] = []
    for ev in evidence:
        for fid in ev.get("fact_ids", []) + ([ev["fact_id"]] if "fact_id" in ev else []):
            if fid in fact_text and fid not in cited:
                cited.append(fid)
    refs = {f"F{i + 1}": fid for i, fid in enumerate(cited[:10])}
    data = {
        "job": f"{job_title} at {company}",
        "overall": result.overall,
        "recommendation": result.recommendation,
        "components": [
            {"label": c.label, "score": c.score, "detail": c.detail} for c in result.components
        ],
        "matched_skills": result.matched_skills,
        "missing_required_skills": result.missing_required,
        "missing_preferred_skills": result.missing_preferred,
        "eligibility_issues": result.eligibility_issues,
        "facts": {ref: fact_text[fid] for ref, fid in refs.items()},
    }
    payload = json.dumps(data, ensure_ascii=False)
    try:
        out = await gateway.generate_structured(
            system=EXPLAIN_PROMPT, user=payload, schema=XExplanation, max_tokens=1200
        )
    except LLMError:
        return None
    x = out.value
    allowed_numbers = _numbers(payload)
    texts = [x.summary, *[s.point for s in x.strengths], *x.gaps]
    if any(not _numbers(t) <= allowed_numbers for t in texts):
        log.info("matching.explanation.rejected", reason="number not in data")
        return None
    strengths = []
    for s in x.strengths:
        ids = [refs[r] for r in s.fact_refs if r in refs]
        if not ids:
            continue  # an uncited claim is dropped
        strengths.append(
            Strength(point=s.point[:200], facts=[FactRef(id=i, text=fact_text[i]) for i in ids])
        )
    return ExplanationOut(
        summary=x.summary[:600],
        strengths=strengths,
        gaps=[g[:200] for g in x.gaps],
        source=f"ai:{out.provider}",
    )


# ---------- computing and storing ----------


def _job_facts(job: Job) -> JobFacts:
    return JobFacts(
        title=job.title,
        location_raw=job.location_raw,
        locations=list(job.locations),
        remote_type=job.remote_type,
        employment_type=job.employment_type,
    )


async def compute_match(
    db: AsyncSession,
    user_id: uuid.UUID,
    job: Job,
    company: str,
    *,
    profile: CandidateProfile,
    revision: int,
    facts: list[ProfileFact],
    gateway: LLMGateway | None,
    cfg: ScoringConfig,
    taxonomy: Taxonomy,
) -> tuple[MatchResult, bool]:
    req_row, llm_called = await ensure_requirements(db, job, company, gateway, taxonomy)
    cand = candidate_from_profile(profile, taxonomy)
    cand.fact_similarities = _similarities(job, facts)
    result = score(_scorable(req_row, taxonomy), _job_facts(job), cand, cfg)
    evidence = _evidence(result, facts, taxonomy)
    explanation = rules_explanation(result, evidence, _fact_map(facts))
    values: dict[str, Any] = {
        "profile_revision": revision,
        "scoring_version": cfg.version,
        "requirements_key": requirements_key(req_row),
        "overall": result.overall,
        "recommendation": result.recommendation,
        "components": result.components_json(),
        "matched_skills": result.matched_skills,
        "missing_required": result.missing_required,
        "missing_preferred": result.missing_preferred,
        "eligibility_issues": result.eligibility_issues,
        "evidence": evidence,
        "explanation": explanation.model_dump_json(),
        "explanation_source": "rules",
        "computed_at": utcnow(),
    }
    stmt = insert(MatchResult).values(id=uuid.uuid4(), user_id=user_id, job_id=job.id, **values)
    await db.execute(
        stmt.on_conflict_do_update(constraint="uq_match_results_user_job", set_=values)
    )
    await db.flush()
    row = (
        await db.execute(
            select(MatchResult)
            .where(MatchResult.user_id == user_id, MatchResult.job_id == job.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return row, llm_called


def is_fresh(row: MatchResult, revision: int, cfg: ScoringConfig, req: JobRequirements) -> bool:
    return (
        row.profile_revision == revision
        and row.scoring_version == cfg.version
        and row.requirements_key == requirements_key(req)
    )


async def _visible_job(db: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID) -> tuple[Job, str]:
    row = (
        await db.execute(
            select(Job, Company.name)
            .join(Company, Company.id == Job.company_id)
            .where(Job.id == job_id, or_(Job.owner_user_id.is_(None), Job.owner_user_id == user_id))
        )
    ).first()
    if row is None:
        raise JobNotFoundError
    return row[0], row[1]


def _requirements_out(row: JobRequirements) -> RequirementsOut:
    return RequirementsOut(
        extractor=row.extractor,
        required_skills=row.required_skills,
        preferred_skills=row.preferred_skills,
        min_years=row.min_years,
        max_years=row.max_years,
        degree_levels=row.degree_levels,
        fields_of_study=row.fields_of_study,
        graduation_year_min=row.graduation_year_min,
        graduation_year_max=row.graduation_year_max,
        eligibility_notes=row.eligibility_notes,
        responsibilities=row.responsibilities,
        dropped=row.dropped,
    )


async def get_match(
    db: AsyncSession,
    user_id: uuid.UUID,
    job_id: uuid.UUID,
    gateway: LLMGateway | None,
    *,
    explain: bool = False,
) -> MatchOut:
    """The user's match for a job, computed if missing or stale. With ``explain``, an
    LLM-written explanation replaces the rules-based one (cached until the score changes)."""
    job, company = await _visible_job(db, user_id, job_id)
    profile, revision = await load_profile(db, user_id)
    cfg, taxonomy = get_config(), get_taxonomy()
    facts = await _facts(db, user_id)

    row = (
        await db.execute(
            select(MatchResult).where(MatchResult.user_id == user_id, MatchResult.job_id == job.id)
        )
    ).scalar_one_or_none()
    req_row = await db.get(JobRequirements, job.id)
    needs = (
        row is None
        or req_row is None
        or _requirements_outdated(req_row, job, gateway)
        or not is_fresh(row, revision, cfg, req_row)
    )
    if needs:
        row, _ = await compute_match(
            db, user_id, job, company, profile=profile, revision=revision, facts=facts,
            gateway=gateway, cfg=cfg, taxonomy=taxonomy,
        )  # fmt: skip
        req_row = await db.get(JobRequirements, job.id)
    assert row is not None and req_row is not None

    explanation = ExplanationOut.model_validate_json(row.explanation or "{}")
    if explain and gateway is not None and not explanation.source.startswith("ai:"):
        cand = candidate_from_profile(profile, taxonomy)
        cand.fact_similarities = _similarities(job, facts)
        result = score(_scorable(req_row, taxonomy), _job_facts(job), cand, cfg)
        ai = await ai_explanation(
            gateway, job.title, company, result, row.evidence, _fact_map(facts)
        )
        if ai is not None:
            explanation = ai
            row.explanation = ai.model_dump_json()
            row.explanation_source = ai.source
    await db.commit()

    summary = await summary_for(db, user_id, job.id)
    return MatchOut(
        job=summary,
        overall=row.overall,
        recommendation=row.recommendation,
        components=[ComponentOut.model_validate(c) for c in row.components],
        matched_skills=row.matched_skills,
        missing_required=row.missing_required,
        missing_preferred=row.missing_preferred,
        eligibility_issues=row.eligibility_issues,
        requirements=_requirements_out(req_row),
        explanation=explanation,
        computed_at=row.computed_at,
        scoring_version=row.scoring_version,
    )


# ---------- recommendations ----------

ProgressCallback = Callable[[int, int], Awaitable[None]]


async def candidate_jobs(
    db: AsyncSession, user_id: uuid.UUID, profile: CandidateProfile, profile_vec: list[float],
    limit: int,
) -> list[tuple[Job, str]]:  # fmt: skip
    """Open jobs that fit the user's location, work-mode and job-type preferences, nearest
    to the profile first."""
    prefs = profile.preferences
    conds: list[ColumnElement[bool]] = [
        Job.status == "open",
        Job.embedding.is_not(None),
        or_(Job.owner_user_id.is_(None), Job.owner_user_id == user_id),
    ]
    place: list[ColumnElement[bool]] = []
    for loc in prefs.locations:
        for term in location_search_terms(loc):
            place.append(Job.location_raw.ilike(f"%{term}%"))
            place.append(cast(Job.locations, Text).ilike(f"%{term}%"))
    if "remote" in prefs.work_modes:
        # Remote jobs open to anyone; remote jobs tied to a preferred place match above.
        place.append(
            and_(
                Job.remote_type == "remote", Job.location_raw.regexp_match(GENERIC_REMOTE_SQL, "i")
            )
        )
    if place:
        conds.append(or_(*place))
    if prefs.employment_types:
        conds.append(Job.employment_type.in_([*prefs.employment_types, "unknown"]))
    # The HNSW index returns the nearest ~40 jobs before the filters above apply; iterative
    # scanning (pgvector 0.8+) keeps searching until `limit` jobs pass them.
    await db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    rows = (
        await db.execute(
            select(Job, Company.name)
            .join(Company, Company.id == Job.company_id)
            .where(*conds)
            .order_by(Job.embedding.cosine_distance(profile_vec))
            .limit(limit)
        )
    ).all()
    return [(job, company) for job, company in rows]


def profile_query(p: CandidateProfile) -> str:
    """What the user is looking for, as one search query: target roles first, then skills,
    summary and projects. Personal details are never included."""
    skills = [s for group in p.skills.model_dump().values() for s in group]
    parts = [
        ", ".join(p.preferences.target_roles),
        ", ".join(skills),
        p.summary,
        *[f"{proj.name}: {proj.description}" for proj in p.projects],
        *[e.role for e in p.experience],
    ]
    return "\n".join(x for x in parts if x.strip())


async def refresh_recommendations(
    db: AsyncSession,
    user_id: uuid.UUID,
    gateway: LLMGateway | None,
    *,
    limit: int,
    llm_budget: int,
    query_vec: list[float] | None = None,
    progress: ProgressCallback | None = None,
) -> dict[str, int]:
    """Score the jobs nearest to the user's profile: to ``query_vec`` (the embedded
    ``profile_query``), else to the mean of the user's fact embeddings. The closest
    ``llm_budget`` jobs without LLM-read requirements get them; the rest use the taxonomy
    extractor."""
    profile, revision = await load_profile(db, user_id)
    facts = await _facts(db, user_id)
    vectors = [v for f in facts if (v := as_list(f.embedding)) is not None]
    profile_vec = query_vec or mean_vector(vectors)
    if profile_vec is None:
        return {"scored": 0, "llm_extractions": 0, "llm_failed": 0}
    cfg, taxonomy = get_config(), get_taxonomy()
    jobs = await candidate_jobs(db, user_id, profile, profile_vec, limit)
    llm_used = 0
    llm_failed = False
    for i, (job, company) in enumerate(jobs):
        # After one failed LLM call (rate limit, outage), use the rules for the rest: retrying
        # every job would make the refresh take many minutes and give the same result.
        use_llm = gateway if llm_used < llm_budget and not llm_failed else None
        _, called = await compute_match(
            db, user_id, job, company, profile=profile, revision=revision, facts=facts,
            gateway=use_llm, cfg=cfg, taxonomy=taxonomy,
        )  # fmt: skip
        llm_used += int(called)
        if called:
            req_row = await db.get(JobRequirements, job.id)
            llm_failed = req_row is not None and req_row.extractor != "llm"
        await db.commit()
        if progress:
            await progress(i + 1, len(jobs))
    return {"scored": len(jobs), "llm_extractions": llm_used, "llm_failed": int(llm_failed)}


async def list_recommendations(
    db: AsyncSession, user_id: uuid.UUID, *, page: int, page_size: int, include_poor: bool
) -> tuple[list[RecommendationItem], int, bool]:
    """Stored matches for open jobs, best first. Returns (items, total, needs_refresh)."""
    try:
        _, revision = await load_profile(db, user_id)
    except NoProfileError:
        return [], 0, False
    cfg = get_config()
    conds = [
        MatchResult.user_id == user_id,
        MatchResult.profile_revision == revision,
        MatchResult.scoring_version == cfg.version,
        Job.status == "open",
    ]
    if not include_poor:
        conds.append(MatchResult.recommendation != "poor")
    base = select(MatchResult).join(Job, Job.id == MatchResult.job_id).where(*conds)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (
        (
            await db.execute(
                base.order_by(MatchResult.overall.desc(), MatchResult.job_id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    stale = await db.scalar(
        select(func.count())
        .select_from(MatchResult)
        .where(
            MatchResult.user_id == user_id,
            or_(
                MatchResult.profile_revision != revision,
                MatchResult.scoring_version != cfg.version,
            ),
        )
    )
    items = [
        RecommendationItem(
            job=await summary_for(db, user_id, r.job_id),
            overall=r.overall,
            recommendation=r.recommendation,
            matched_skills=r.matched_skills[:6],
            missing_required=r.missing_required[:6],
            eligibility_issues=r.eligibility_issues,
        )
        for r in rows
    ]
    return items, total, bool(stale)


async def drop_stale(db: AsyncSession, user_id: uuid.UUID) -> None:
    _, revision = await load_profile(db, user_id)
    await db.execute(
        delete(MatchResult).where(
            MatchResult.user_id == user_id, MatchResult.profile_revision != revision
        )
    )
    await db.commit()


async def skill_gaps(db: AsyncSession, user_id: uuid.UUID, top: int = 50) -> GapsOut:
    """Skills most often required by the user's best current matches."""
    _, revision = await load_profile(db, user_id)
    rows = (
        await db.execute(
            select(MatchResult.missing_required, MatchResult.matched_skills, Job.title)
            .join(Job, Job.id == MatchResult.job_id)
            .where(
                MatchResult.user_id == user_id,
                MatchResult.profile_revision == revision,
                MatchResult.scoring_version == get_config().version,
                Job.status == "open",
            )
            .order_by(MatchResult.overall.desc())
            .limit(top)
        )
    ).all()
    missing: Counter[str] = Counter()
    have: Counter[str] = Counter()
    examples: dict[str, list[str]] = {}
    for miss, matched, title in rows:
        for s in miss:
            missing[s] += 1
            examples.setdefault(s, [])
            if len(examples[s]) < 3 and title not in examples[s]:
                examples[s].append(title)
        for s in matched:
            have[s] += 1
    return GapsOut(
        based_on=len(rows),
        missing=[
            SkillCount(skill=s, jobs=n, examples=examples[s]) for s, n in missing.most_common(10)
        ],
        in_demand_you_have=[
            SkillCount(skill=s, jobs=n, examples=[]) for s, n in have.most_common(10)
        ],
    )
