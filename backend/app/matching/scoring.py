"""Deterministic job-fit scoring. Pure functions over plain data, fully unit-tested.

The LLM never changes a number here: it may only explain the result afterwards.
"""

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings
from app.discovery.normalize import location_search_terms, normalize_location
from app.matching.requirements import DEGREE_RANK, Requirements

# ---------- config ----------


@dataclass(frozen=True)
class ScoringConfig:
    version: str
    weights: dict[str, float]
    strong: float
    possible: float
    internship_weight: float
    points_per_missing_year: float
    gate_missing_years: float
    semantic_floor: float
    semantic_ceiling: float
    top_facts: int
    cap_no_required_skill: bool = True
    no_fit_evidence: float = 40


def load_config(data: dict[str, Any]) -> ScoringConfig:
    exp, sem, rec = data["experience"], data["semantic"], data["recommendation"]
    return ScoringConfig(
        version=str(data["version"]),
        weights={k: float(v) for k, v in data["weights"].items()},
        strong=float(rec["strong"]),
        possible=float(rec["possible"]),
        internship_weight=float(exp["internship_weight"]),
        points_per_missing_year=float(exp["points_lost_per_missing_year"]),
        gate_missing_years=float(exp["gate_missing_years"]),
        semantic_floor=float(sem["floor"]),
        semantic_ceiling=float(sem["ceiling"]),
        top_facts=int(sem["top_facts"]),
        no_fit_evidence=float(data.get("no_fit_evidence", 40)),
        cap_no_required_skill=bool(
            (data.get("skills") or {}).get("cap_when_no_required_skill", True)
        ),
    )


def scoring_file() -> Path:
    configured = get_settings().scoring_file
    if configured:
        return Path(configured)
    for candidate in (Path("config/scoring.yaml"), Path("../config/scoring.yaml")):
        if candidate.exists():
            return candidate
    return Path(__file__).parents[3] / "config" / "scoring.yaml"


@lru_cache
def get_config() -> ScoringConfig:
    return load_config(yaml.safe_load(scoring_file().read_text(encoding="utf-8")))


# ---------- inputs ----------


@dataclass
class Candidate:
    skills: set[str]  # canonical (or cleaned) skill names
    experience_months: float  # full-time/part-time/contract work
    internship_months: float
    degree_levels: list[str]
    fields_of_study: list[str]
    graduation_years: list[int]
    preferred_locations: list[str]
    work_modes: list[str]
    employment_types: list[str]
    fact_similarities: list[tuple[str, float]] = field(default_factory=list)  # (fact id, cos)
    target_roles: list[str] = field(default_factory=list)


@dataclass
class JobFacts:
    title: str
    location_raw: str
    locations: list[str]
    remote_type: str
    employment_type: str


@dataclass
class Component:
    key: str
    label: str
    weight: float
    score: float | None  # 0-100, None = not assessed
    detail: str


@dataclass
class MatchScore:
    overall: int
    recommendation: str
    components: list[Component]
    matched_skills: list[str]
    missing_required: list[str]
    missing_preferred: list[str]
    eligibility_issues: list[str]
    top_facts: list[tuple[str, float]]

    def components_json(self) -> list[dict[str, Any]]:
        return [asdict(c) for c in self.components]


# ---------- helpers ----------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
)}  # fmt: skip


def parse_month(value: str, *, today: date | None = None) -> tuple[int, int] | None:
    """'May 2025', '2025-05', '05/2025', '2025', 'Present' -> (year, month)."""
    v = value.strip().lower()
    today = today or date.today()
    if not v:
        return None
    if v in ("present", "current", "now", "ongoing", "till date", "to date"):
        return today.year, today.month
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})", v):
        return int(m[1]), int(m[2])
    if m := re.fullmatch(r"(\d{1,2})[-/.](\d{4})", v):
        return int(m[2]), int(m[1])
    if m := re.fullmatch(r"([a-z]{3})[a-z]*\.?,?\s*'?(\d{2}|\d{4})", v):
        if m[1] in _MONTHS:
            year = int(m[2]) + (2000 if len(m[2]) == 2 else 0)
            return year, _MONTHS[m[1]]
    if m := re.fullmatch(r"(\d{4})", v):
        return int(m[1]), 6  # a bare year: assume mid-year
    return None


def months_between(start: str, end: str, *, today: date | None = None) -> float:
    a = parse_month(start, today=today)
    b = parse_month(end or "present", today=today)
    if not a or not b:
        return 0.0
    months = (b[0] - a[0]) * 12 + (b[1] - a[1]) + 1  # inclusive of both months
    return float(max(0, min(months, 600)))


_DEGREE_TEXT = [
    ("phd", r"ph\.?\s?d|doctor"),
    ("master", r"\bm\.?\s?tech|\bm\.?\s?e\b|\bm\.?\s?sc|\bmca\b|\bmba\b|master|\bm\.?\s?s\b"),
    ("bachelor", r"\bb\.?\s?tech|\bb\.?\s?e\b|\bb\.?\s?sc|\bbca\b|\bb\.?\s?com"
                 r"|\bb\.?\s?a\b|bachelor"),
    ("diploma", r"diploma|polytechnic"),
]  # fmt: skip


def degree_level(degree: str) -> str | None:
    for level, pattern in _DEGREE_TEXT:
        if re.search(pattern, degree, re.I):
            return level
    return None


def _location_matches(job_locations: list[str], preferred: list[str]) -> bool:
    job_text = normalize_location(" | ".join(job_locations))
    for pref in preferred:
        for term in location_search_terms(pref):
            if normalize_location(term) and normalize_location(term) in job_text:
                return True
    return False


# Remote jobs with these location texts are open to anyone (or to Asia, which includes India).
GENERIC_REMOTE = re.compile(
    r"^\W*(remote|anywhere|worldwide|global|work from home)?\W*$"
    r"|\b(anywhere|worldwide|global|apac|asia)\b",
    re.I,
)


def _remote_open_to(job: "JobFacts", preferred: list[str]) -> bool:
    """Whether a remote job can be done from the candidate's preferred locations. A remote job
    listed only for other countries ("Remote, United States") usually needs the right to work
    there."""
    if not preferred or GENERIC_REMOTE.search(job.location_raw or ""):
        return True
    locs = job.locations or [job.location_raw]
    if all(GENERIC_REMOTE.search(loc) for loc in locs):
        return True
    return _location_matches(locs, preferred)


FIT_COMPONENTS = frozenset({"required_skills", "preferred_skills", "role", "semantic"})

# Words that say how senior or what kind of contract a role is, not what the work is.
_ROLE_NOISE = frozenset(
    "senior sr junior jr lead staff principal head chief intern internship trainee fresher "
    "graduate entry level associate i ii iii iv 1 2 3 of and the for in a an to with".split()
)
_ROLE_SYNONYMS = {"developer": "engineer", "dev": "engineer", "engineering": "engineer",
                  "programmer": "engineer", "sde": "software", "swe": "software",
                  "frontend": "front", "backend": "back"}  # fmt: skip
_ROLE_PHRASES = {"machine learning": "ml", "artificial intelligence": "ai",
                 "full stack": "fullstack", "data scientist": "data science"}  # fmt: skip


def _role_words(text: str) -> set[str]:
    text = text.lower().replace("-", " ")
    for phrase, short in _ROLE_PHRASES.items():
        text = text.replace(phrase, short)
    words = re.findall(r"[a-z0-9+#]+", text)
    return {_ROLE_SYNONYMS.get(w, w) for w in words if w not in _ROLE_NOISE}


def role_match(title: str, target_roles: list[str]) -> tuple[str, float] | None:
    """(best target role, share of its words in the title), or None without target roles."""
    title_words = _role_words(title)
    best: tuple[str, float] | None = None
    for role in target_roles:
        words = _role_words(role)
        if not words:
            continue
        ratio = len(words & title_words) / len(words)
        if best is None or ratio > best[1]:
            best = (role, ratio)
    return best


def _weighted(comps: list["Component"]) -> float | None:
    """Weighted mean of the assessed components, or None if none could be assessed."""
    assessed = [c for c in comps if c.score is not None]
    total = sum(c.weight for c in assessed)
    return sum(c.weight * (c.score or 0) for c in assessed) / total if total else None


def _fmt_years(months: float) -> str:
    years = months / 12
    if years < 1:
        return f"about {round(months)} months"
    return f"about {years:.1f} years".replace(".0 years", " years")


# ---------- components ----------


def _skills_component(
    key: str, label: str, weight: float, wanted: list[str], have: set[str]
) -> tuple[Component, list[str], list[str]]:
    if not wanted:
        return Component(key, label, weight, None, "The job doesn't list any."), [], []
    have_lower = {s.lower() for s in have}
    matched = [s for s in wanted if s.lower() in have_lower]
    missing = [s for s in wanted if s.lower() not in have_lower]
    score = 100 * len(matched) / len(wanted)
    detail = f"You have {len(matched)} of {len(wanted)}."
    return Component(key, label, weight, score, detail), matched, missing


def score(req: Requirements, job: JobFacts, cand: Candidate, cfg: ScoringConfig) -> MatchScore:
    w = cfg.weights
    comps: list[Component] = []
    issues: list[str] = []
    caps: list[str] = []  # "possible" or "poor"

    c_req, matched_req, missing_req = _skills_component(
        "required_skills", "Required skills", w["required_skills"], req.required_skills, cand.skills
    )
    c_pref, matched_pref, missing_pref = _skills_component(
        "preferred_skills", "Preferred skills", w["preferred_skills"], req.preferred_skills,
        cand.skills,
    )  # fmt: skip
    comps += [c_req, c_pref]
    if cfg.cap_no_required_skill and req.required_skills and not matched_req:
        issues.append("Your profile shows none of the skills this job requires.")
        caps.append("poor")

    # Role: how much of one of your target roles the job title contains.
    role = role_match(job.title, cand.target_roles)
    if role is not None:
        best_role, ratio = role
        comps.append(
            Component(
                "role",
                "Role",
                w.get("role", 0),
                100 * ratio,
                f"The title shares {round(100 * ratio)}% of the words of '{best_role}'.",
            )
        )
    else:
        comps.append(
            Component("role", "Role", w.get("role", 0), None, "Add target roles to your profile.")
        )

    # Semantic relevance: mean of the top-k fact similarities.
    top = sorted(cand.fact_similarities, key=lambda f: -f[1])[: cfg.top_facts]
    if top:
        mean = sum(s for _, s in top) / len(top)
        span = cfg.semantic_ceiling - cfg.semantic_floor
        sem = max(0.0, min(100.0, 100 * (mean - cfg.semantic_floor) / span))
        comps.append(
            Component(
                "semantic",
                "Relevance to your experience",
                w["semantic"],
                sem,
                f"Similarity {mean:.2f} to your closest profile facts.",
            )
        )
    else:
        comps.append(
            Component(
                "semantic",
                "Relevance to your experience",
                w["semantic"],
                None,
                "Not computed yet (the job or your profile is still being indexed).",
            )
        )

    # Experience.
    have_months = cand.experience_months + cfg.internship_weight * cand.internship_months
    if req.min_years is None:
        comps.append(
            Component(
                "experience", "Experience", w["experience"], 100, "The job doesn't state a minimum."
            )
        )
    else:
        missing_years = req.min_years - have_months / 12
        exp_score = (
            100.0
            if missing_years <= 0
            else max(0.0, 100 - cfg.points_per_missing_year * missing_years)
        )
        detail = f"Asks for {req.min_years}+ years; you have {_fmt_years(have_months)}"
        detail += " (internships count half)." if cand.internship_months else "."
        comps.append(Component("experience", "Experience", w["experience"], exp_score, detail))
        if missing_years > cfg.gate_missing_years:
            issues.append(f"Asks for {req.min_years}+ years of experience.")
            caps.append("possible")

    # Education.
    edu_parts: list[float] = []
    edu_notes: list[str] = []
    if req.degree_levels:
        need = min(DEGREE_RANK[lvl] for lvl in req.degree_levels if lvl in DEGREE_RANK)
        best = max((DEGREE_RANK.get(lvl, 0) for lvl in cand.degree_levels), default=0)
        edu_parts.append(100 if best >= need else 0)
        edu_notes.append(
            "degree level matches" if best >= need else "degree level is below what's asked"
        )
    if req.fields_of_study:
        mine = " ".join(cand.fields_of_study).lower()
        ok = any(
            any(word in mine for word in f.lower().split() if len(word) > 3)
            for f in req.fields_of_study
        )
        edu_parts.append(100 if ok else 50)
        edu_notes.append("field of study matches" if ok else "field of study may differ")
    if req.graduation_year_min or req.graduation_year_max:
        lo = req.graduation_year_min or 1900
        hi = req.graduation_year_max or 2100
        ok = any(lo <= y <= hi for y in cand.graduation_years)
        edu_parts.append(100 if ok else 0)
        rng = (
            f"{lo}"
            if lo == hi
            else f"{req.graduation_year_min or '…'}–{req.graduation_year_max or '…'}"
        )
        if not cand.graduation_years:
            edu_notes.append(f"wants graduation year {rng}; add yours to your profile")
        elif ok:
            edu_notes.append(f"graduation year in {rng}")
        else:
            edu_notes.append(f"graduation year outside {rng}")
            issues.append(f"Open only to graduation years {rng}.")
            caps.append("poor")
    if edu_parts:
        comps.append(
            Component(
                "education",
                "Education",
                w["education"],
                sum(edu_parts) / len(edu_parts),
                "; ".join(edu_notes).capitalize() + ".",
            )
        )
    else:
        comps.append(
            Component(
                "education",
                "Education",
                w["education"],
                100,
                "The job doesn't state degree or graduation-year limits.",
            )
        )

    # Location and work mode.
    locs = job.locations or ([job.location_raw] if job.location_raw else [])
    if job.remote_type == "remote" and not _remote_open_to(job, cand.preferred_locations):
        comps.append(
            Component(
                "location",
                "Location and work mode",
                w["location"],
                0,
                f"Remote, but only from {job.location_raw}.",
            )
        )
        issues.append("Remote only from places outside your preferred locations.")
        caps.append("possible")
    elif job.remote_type == "remote":
        ok = "remote" in cand.work_modes
        comps.append(
            Component(
                "location",
                "Location and work mode",
                w["location"],
                100 if ok else 60,
                "Remote job." + ("" if ok else " You haven't selected remote work."),
            )
        )
    elif not locs:
        comps.append(
            Component(
                "location",
                "Location and work mode",
                w["location"],
                None,
                "The job doesn't say where it is.",
            )
        )
    elif not cand.preferred_locations:
        comps.append(
            Component(
                "location",
                "Location and work mode",
                w["location"],
                None,
                "Add preferred locations to your profile to assess this.",
            )
        )
    elif _location_matches(locs, cand.preferred_locations):
        comps.append(
            Component(
                "location",
                "Location and work mode",
                w["location"],
                100,
                f"{job.location_raw} is in your preferred locations.",
            )
        )
    else:
        comps.append(
            Component(
                "location",
                "Location and work mode",
                w["location"],
                0,
                f"{job.location_raw} isn't in your preferred locations.",
            )
        )
        issues.append("Not in your preferred locations.")
        caps.append("possible")

    if (
        job.employment_type != "unknown"
        and cand.employment_types
        and job.employment_type not in cand.employment_types
    ):
        label = job.employment_type.replace("_", "-")
        issues.append(
            f"It's {'an' if label[0] in 'aeiou' else 'a'} {label} role, which you haven't selected."
        )
        caps.append("possible")

    # Overall = fit x eligibility. Fit (skills, relevance) says how well you match the work;
    # eligibility (experience, education, location) scales it down when you fall short. A job
    # with no restrictions is not, by itself, evidence that it fits you.
    fit = _weighted([c for c in comps if c.key in FIT_COMPONENTS]) or 0.0
    if c_req.score is None and c_pref.score is None:
        # Relevance alone can't tell a recruiter post from an engineering one, so without any
        # skills to compare, fit needs the role (title) to rise above the neutral value.
        role_assessed = any(c.key == "role" and c.score is not None for c in comps)
        sem_assessed = any(c.key == "semantic" and c.score is not None for c in comps)
        if not role_assessed:
            fit = min(fit, cfg.no_fit_evidence) if sem_assessed else cfg.no_fit_evidence
        issues.append("The job lists no skills to compare with yours; read the description.")
        caps.append("possible")
    eligibility = _weighted([c for c in comps if c.key not in FIT_COMPONENTS])
    overall = round(fit * (eligibility if eligibility is not None else 100) / 100)

    rec = "strong" if overall >= cfg.strong else "possible" if overall >= cfg.possible else "poor"
    if "poor" in caps:
        rec = "poor"
    elif "possible" in caps and rec == "strong":
        rec = "possible"

    for c in comps:
        if c.score is not None:
            c.score = round(c.score, 1)
    return MatchScore(
        overall=overall,
        recommendation=rec,
        components=comps,
        matched_skills=matched_req + [s for s in matched_pref if s not in matched_req],
        missing_required=missing_req,
        missing_preferred=missing_pref,
        eligibility_issues=issues,
        top_facts=top,
    )
