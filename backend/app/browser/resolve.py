"""Decide what to put in each field, following the fill policy of its canonical key.

| Category  | Filled with |
|-----------|-------------|
| profile   | the profile's own value (contact details, links, education, experience) |
| document  | only documents the user approved for this application |
| question  | an answer drafted from the profile and fact-checked (always shown in review) |
| bank      | salary, notice period, availability, relocation: the user's saved answer only |
| sensitive | never filled by the agent: only an answer the user gives for this application |
| consent   | only the user's own choice for this application; a required box pauses to ask |
| unknown   | the user's answer for this application, otherwise left for the user |

An answer the user gives for this application (``Context.user_answers``) is used for any field;
for a consent or declaration box, only an explicit tick. Nothing is ever guessed: no value means
the field is left for the user, and a required field left for the user pauses the run.
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from app.browser.fields import category_of
from app.browser.formmodel import FormField, Option
from app.documents import questions as qa
from app.schemas.profile import CandidateProfile

Status = Literal["filled", "needs_user", "skipped", "left_for_user"]
Source = Literal["profile", "document", "ai", "answer_bank", "user", "none"]

_BANK_CATEGORY = {
    "expected_ctc": "salary",
    "current_ctc": "salary",
    "notice_period": "notice_availability",
    "start_date": "notice_availability",
    "relocation": "notice_availability",
    "years_experience": "other",
}


@dataclass
class Drafted:
    text: str
    fact_ids: list[str]
    note: str = ""


# question text -> a fact-checked draft, or None when the profile can't answer it
QuestionDrafter = Callable[[str], Awaitable[Drafted | None]]


@dataclass
class Context:
    profile: CandidateProfile
    documents: dict[str, str] = field(default_factory=dict)  # resume|cover_letter -> file path
    cover_letter_text: str = ""
    bank: list[qa.BankEntry] = field(default_factory=list)
    user_answers: dict[str, str] = field(default_factory=dict)  # field ref -> the user's answer
    drafter: QuestionDrafter | None = None


@dataclass
class Resolution:
    ref: str
    key: str
    category: str
    status: Status
    value: str | None = None  # what to type, the option value to choose, or a file path
    display: str = ""  # what the user sees in review
    source: Source = "none"
    note: str = ""
    fact_ids: list[str] = field(default_factory=list)


# ---------- choosing an option ----------

_DEGREE_WORDS = {
    "bachelor": r"bachelor|b\.?\s?tech|b\.?\s?e\b|b\.?\s?sc|bca|b\.?\s?com|\bba\b|undergrad",
    "master": r"master|m\.?\s?tech|m\.?\s?e\b|m\.?\s?sc|mca|mba|postgrad",
    "doctorate": r"ph\.?\s?d|doctor",
    "diploma": r"diploma|associate",
}


def _norm(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9+#.]+", s.casefold()))


def _degree_level(text: str) -> str | None:
    for level, pat in _DEGREE_WORDS.items():
        if re.search(pat, text, re.I):
            return level
    return None


def choose_option(options: list[Option], wanted: str, key: str = "") -> Option | None:
    """The option meaning ``wanted``, or None if none clearly does."""
    real = [
        o
        for o in options
        if o.value.strip() and not re.match(r"^\W*(select|please|--)", o.label, re.I)
    ]
    w = _norm(wanted)
    if not w:
        return None
    for o in real:
        if _norm(o.label) == w or _norm(o.value) == w:
            return o
    if key == "degree":
        level = _degree_level(wanted)
        exact = [o for o in real if _norm(wanted) in _norm(o.label)]
        if len(exact) == 1:
            return exact[0]
        same = [o for o in real if level and _degree_level(o.label) == level]
        if len(same) == 1:
            return same[0]
        return None
    first = w.split()[0]
    if first in ("yes", "no"):
        hits = [o for o in real if _norm(o.label).split()[:1] == [first]]
        return hits[0] if len(hits) == 1 else None
    hits = [o for o in real if w in _norm(o.label) or _norm(o.label) in w]
    return hits[0] if len(hits) == 1 else None


# ---------- values from the profile ----------


def _best_education(p: CandidateProfile):  # type: ignore[no-untyped-def]
    if not p.education:
        return None
    return max(p.education, key=lambda e: e.graduation_year or 0)


def profile_value(key: str, p: CandidateProfile) -> str | None:
    me = p.personal
    names = me.full_name.split()
    edu = _best_education(p)
    current = [e for e in p.experience if not e.end_date and e.organization]
    values: dict[str, str | None] = {
        "full_name": me.full_name or None,
        "first_name": names[0] if names else None,
        "last_name": " ".join(names[1:]) if len(names) > 1 else None,
        "email": me.email or None,
        "phone": me.phone or None,
        # "India" is the profile's default country, not a city the user gave.
        "location_city": me.current_location
        if me.current_location.strip().lower() not in ("", "india")
        else None,
        "linkedin_url": me.linkedin_url or None,
        "github_url": me.github_url or None,
        "portfolio_url": me.portfolio_url or me.github_url or None,
        "school": edu.institution if edu and edu.institution else None,
        "degree": edu.degree if edu and edu.degree else None,
        "discipline": edu.branch if edu and edu.branch else None,
        "graduation_year": str(edu.graduation_year) if edu and edu.graduation_year else None,
        "cgpa": f"{edu.cgpa:g}" if edu and edu.cgpa is not None else None,
        "current_company": current[0].organization if current else None,
        "skills_list": ", ".join(
            list(dict.fromkeys(s for g in p.skills.model_dump().values() for s in g))[:20]
        )
        or None,
    }
    return values.get(key)


# ---------- the policy ----------


def _fit(f: FormField, r: Resolution, wanted: str) -> Resolution:
    """Turn a wanted answer into something the field accepts (an option for choices)."""
    if f.type in ("select", "radio"):
        opt = choose_option(f.options, wanted, r.key)
        if opt is None:
            r.status, r.value = "needs_user", None
            r.note = f"Your answer “{wanted[:80]}” doesn't match any of the choices. Pick one."
            return r
        r.value, r.display = opt.value, opt.label
    elif f.type == "checkbox_group":
        r.status, r.value = "needs_user", None
        r.note = "Choose the options yourself."
        return r
    else:
        r.value, r.display = wanted, wanted
    r.status = "filled"
    return r


YES = frozenset({"yes", "on", "true", "checked", "1", "i agree"})


def _consent(f: FormField, r: Resolution, user: str | None) -> Resolution:
    """Consent and declaration boxes: never the agent's decision. A box is ticked only when
    the user ticked it in ApplyP for this application; a required one pauses to ask."""
    if user is not None:
        r.source = "user"
        if f.type == "checkbox":
            if user.strip().lower() in YES:
                r.status, r.value, r.display = "filled", "on", "Ticked by you"
                r.note = "You ticked this in ApplyP; the agent ticked it for you."
            else:
                r.status = "needs_user" if f.required else "left_for_user"
                r.note = "You chose not to tick this."
            return r
        if f.type != "checkbox_group":
            return _fit(f, r, user)
    r.status = "needs_user" if f.required else "left_for_user"
    r.note = (
        "Only you can agree to this. Tick it in ApplyP and the agent will tick it for you."
        if f.required
        else "Consent and declaration boxes are left for you."
    )
    return r


def _missing(f: FormField, r: Resolution, note: str) -> Resolution:
    r.status = "needs_user" if f.required else "skipped"
    r.note = note
    return r


async def resolve(f: FormField, key: str, ctx: Context) -> Resolution:
    category = category_of(key)
    r = Resolution(ref=f.ref, key=key, category=category, status="needs_user")

    if category == "consent" or (f.type == "checkbox" and category != "document"):
        return _consent(f, r, ctx.user_answers.get(f.ref))

    user = ctx.user_answers.get(f.ref)
    if user:
        r.source = "user"
        if f.type == "file":
            return _missing(f, r, "Uploads come only from documents you approved.")
        return _fit(f, r, user)

    if category == "sensitive":
        r.status = "needs_user" if f.required else "left_for_user"
        r.note = (
            "ApplyP never answers work authorization, visa, demographic or legal questions. "
            "Answer it yourself for this application."
        )
        return r

    if category == "document":
        kind = "cover_letter" if key == "cover_letter_upload" else "resume"
        path = ctx.documents.get(kind)
        if not path:
            label = "cover letter" if kind == "cover_letter" else "resume"
            return _missing(f, r, f"Approve a tailored {label} for this job to upload it.")
        r.status, r.value, r.source = "filled", path, "document"
        r.display = f"Your approved {kind.replace('_', ' ')}"
        return r

    if category == "bank" or key == "years_experience":
        saved = qa.find_in_bank(f.label, _BANK_CATEGORY.get(key, "other"), ctx.bank) or next(
            (b for b in ctx.bank if qa.similarity(f.label, b.question) >= qa.BANK_MATCH), None
        )
        if saved is None:
            return _missing(
                f,
                r,
                "ApplyP doesn't guess this. Answer it, and save it in your answer bank to reuse.",
            )
        r.source = "answer_bank"
        return _fit(f, r, saved.answer)

    if category == "profile":
        value = profile_value(key, ctx.profile)
        if value is None:
            return _missing(f, r, "Not in your profile.")
        r.source = "profile"
        return _fit(f, r, value)

    if category == "question":
        if key == "cover_letter_text" and ctx.cover_letter_text:
            r.source = "document"
            return _fit(f, r, ctx.cover_letter_text)
        saved = next(
            (b for b in ctx.bank if qa.similarity(f.label, b.question) >= qa.BANK_MATCH), None
        )
        if saved is not None:
            r.source = "answer_bank"
            return _fit(f, r, saved.answer)
        if ctx.drafter is None or not f.label:
            return _missing(f, r, "Answer this question yourself.")
        drafted = await ctx.drafter(f.label)
        if drafted is None:
            return _missing(f, r, "Your profile doesn't say enough to answer this honestly.")
        r.source, r.fact_ids, r.note = "ai", drafted.fact_ids, drafted.note
        return _fit(f, r, drafted.text)

    return _missing(f, r, "ApplyP couldn't tell what this field asks for. Fill it yourself.")
