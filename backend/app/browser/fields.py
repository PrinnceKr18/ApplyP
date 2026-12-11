"""Canonical form fields: what a field on an application form asks for, and how it may be filled.

Every field the agent sees is mapped to one of these keys (or ``unknown``). The key's category
decides the fill policy (``resolve.py``):

- ``profile``: filled from the profile (contact details, links, education, experience);
- ``document``: only documents the user approved for this application;
- ``question``: free-text questions, drafted from the profile and fact-checked;
- ``bank``: salary, notice period, availability, relocation: only the user's saved answers;
- ``sensitive``: work authorization, visa, EEO, demographic, legal: never filled by the agent,
  only with an answer the user gives for this application;
- ``consent``: consent and declaration boxes: always left for the user to tick;
- ``unknown``: anything else goes to the user.
"""

import re
from dataclasses import dataclass
from typing import Literal

Category = Literal["profile", "document", "question", "bank", "sensitive", "consent", "unknown"]


@dataclass(frozen=True)
class Canonical:
    key: str
    category: Category
    patterns: tuple[str, ...]  # matched against the field's label, case-insensitively
    input_types: tuple[str, ...] = ()  # if set, only these input types (e.g. "file")


def _c(key: str, category: Category, *patterns: str, types: tuple[str, ...] = ()) -> Canonical:
    return Canonical(key, category, patterns, types)


FILE = ("file",)
TEXTUAL = ("text", "textarea", "email", "tel", "url", "number", "select", "radio", "search")

# Order matters: the first match wins, so specific entries come before general ones.
CANONICAL: tuple[Canonical, ...] = (
    # documents (file inputs only)
    _c("cover_letter_upload", "document", r"cover\s*letter", types=FILE),
    _c("resume_upload", "document", r"resume|\bcv\b|curriculum vitae|upload", types=FILE),
    # consent and declarations
    _c("declaration", "consent", r"\bi declare\b|declaration|true to the best of my|certify that"),
    _c(
        "consent_data",
        "consent",
        r"\bconsent\b|\bi agree\b|privacy (policy|notice)|gdpr"
        r"|processing (of )?my (personal )?data",
    ),
    # sensitive: legal, authorization, demographic
    _c("criminal_record", "sensitive", r"criminal|convicted|offen[cs]e|arrested"),
    _c(
        "visa_sponsorship",
        "sensitive",
        r"sponsor(ship)?\b|require (a )?visa|visa (status|support|required)",
    ),
    _c(
        "work_authorization",
        "sensitive",
        r"(legally )?(authori[sz]ed|eligible|permitted) to work|work (authori[sz]ation|permit)"
        r"|right to work|citizenship|nationality",
    ),
    _c("eeo_gender", "sensitive", r"^\W*gender\b|gender identity|\bsex\b"),
    _c("eeo_pronouns", "sensitive", r"pronoun"),
    _c("eeo_race", "sensitive", r"\brace\b|ethnicity|ethnic"),
    _c("eeo_veteran", "sensitive", r"veteran"),
    _c("eeo_disability", "sensitive", r"disabilit|handicap|\bpwd\b"),
    _c("eeo_age", "sensitive", r"^\W*age( range| group)?\W*$|\bage range\b"),
    _c(
        "reservation_category",
        "sensitive",
        r"^\W*category\W*$|caste|reservation|\bsc/st\b|\bobc\b|religion|marital",
    ),
    _c("date_of_birth", "sensitive", r"date of birth|\bdob\b|birth ?date|\bborn\b"),
    # bank only: compensation and availability
    _c(
        "expected_ctc",
        "bank",
        r"expected (ctc|salary|compensation|pay|stipend)|salary expectation|desired (salary|pay)",
    ),
    _c(
        "current_ctc",
        "bank",
        r"current (ctc|salary|compensation|stipend)|present (ctc|salary)|\bctc\b|\bsalary\b",
    ),
    _c("notice_period", "bank", r"notice period|serving notice"),
    _c(
        "start_date",
        "bank",
        r"(earliest|available|availability|when can you) .*(join|start)|joining date|start date"
        r"|date you can join|availability",
    ),
    _c("relocation", "bank", r"relocat|willing to (move|work from)|open to working from"),
    # free-text questions
    _c("additional_info", "question", r"additional information|anything else"),
    _c("cover_letter_text", "question", r"cover\s*letter", types=("textarea",)),
    _c(
        "motivation_question",
        "question",
        r"why (do )?you want|why (are you|this|us|our)|why .*\bjoin\b|interests? you|what excites"
        r"|motivat",
    ),
    _c(
        "project_question",
        "question",
        r"project|describe a time|tell us about (a|an|something)|example of",
    ),
    _c("suitability_question", "question", r"why should we|what makes you|good fit|strengths?"),
    # links
    _c("linkedin_url", "profile", r"linked\s*in"),
    _c("github_url", "profile", r"^\W*git\s*hub( (url|profile|link))?\W*$|github (url|profile)"),
    _c("portfolio_url", "profile", r"portfolio|personal (website|site)|\bwebsite\b|github or"),
    # identity and contact
    _c("first_name", "profile", r"first name|given name|forename"),
    _c("last_name", "profile", r"last name|surname|family name"),
    _c("full_name", "profile", r"full name|^\W*name\W*$|your name|candidate name"),
    _c("email", "profile", r"e-?mail"),
    _c("phone", "profile", r"phone|mobile|contact (number|no)|whatsapp"),
    _c("location_city", "profile", r"\bcity\b|location|where do you live|current address"),
    # education
    _c("cgpa", "profile", r"cgpa|\bgpa\b|percentage|grade point"),
    _c(
        "graduation_year",
        "profile",
        r"graduat(ion|ing)|year of (passing|completion)|pass(ing)? ?out|end date year"
        r"|batch\b",
    ),
    _c(
        "degree",
        "profile",
        r"^\W*degree\W*$|highest (qualification|degree|education)|qualification",
    ),
    _c("discipline", "profile", r"discipline|branch|specialization|specialisation|major\b|stream"),
    _c("school", "profile", r"school|college|university|institut"),
    # experience
    _c(
        "years_experience",
        "profile",
        r"(total|years of|yrs of) experience|experience \(years\)|how many years",
    ),
    _c("current_company", "profile", r"current (company|employer|organi[sz]ation)"),
    _c("skills_list", "profile", r"\bskills?\b"),
)

BY_KEY: dict[str, Canonical] = {c.key: c for c in CANONICAL}
KEYS: tuple[str, ...] = tuple(c.key for c in CANONICAL) + ("free_text_question", "unknown")


def category_of(key: str) -> Category:
    if key == "free_text_question":
        return "question"
    return BY_KEY[key].category if key in BY_KEY else "unknown"


_COMPILED = tuple((c, tuple(re.compile(p, re.I) for p in c.patterns)) for c in CANONICAL)


def match_label(label: str, input_type: str) -> str | None:
    """The canonical key whose patterns match ``label`` for this kind of input, if any."""
    text = " ".join(label.split())
    for c, patterns in _COMPILED:
        if c.input_types and input_type not in c.input_types:
            continue
        if input_type == "file" and not c.input_types:
            continue  # a file input is only ever a document
        if any(p.search(text) for p in patterns):
            return c.key
    return None
