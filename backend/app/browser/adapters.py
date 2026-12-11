"""Site adapters: what is known about a family of application forms.

An adapter recognises its forms, maps field names it knows for certain (``field_overrides``,
regular expressions over the field's name), and says which buttons move to the next step and
which one is the final submit. The generic adapter uses wording heuristics only.

The final-submit check is deliberately broad: a button that might submit is treated as
submit, and the agent never clicks it (submission is M7, and needs the user's approval).
"""

import re
from dataclasses import dataclass, field

from app.browser.formmodel import Button, Page

_NEXT = re.compile(
    r"^\W*(next|continue|save (and|&) continue|save & next|proceed|next step)\b", re.I
)
_BACK = re.compile(r"^\W*(back|previous|prev)\b", re.I)
_SUBMIT = re.compile(
    r"submit|apply|send( my)? application|send\b|finish|complete( application)?|confirm|done"
    r"|sign in|log ?in|verify",
    re.I,
)


@dataclass(frozen=True)
class Adapter:
    name: str
    field_overrides: dict[str, str] = field(default_factory=dict)

    def matches(self, page: Page) -> bool:  # pragma: no cover - overridden
        return False

    def is_back(self, b: Button) -> bool:
        return bool(_BACK.search(b.text))

    def is_next(self, b: Button) -> bool:
        return bool(_NEXT.search(b.text)) and not self.is_final_submit(b)

    def is_final_submit(self, b: Button) -> bool:
        if _NEXT.search(b.text) and not _SUBMIT.search(b.text.replace("continue", "")):
            return False
        if _BACK.search(b.text):
            return False
        return bool(_SUBMIT.search(b.text)) or (b.type == "submit" and b.in_form)

    def next_button(self, page: Page) -> Button | None:
        nexts = [b for b in page.buttons if self.is_next(b)]
        return nexts[-1] if nexts else None

    def submit_button(self, page: Page) -> Button | None:
        subs = [b for b in page.buttons if b.in_form and self.is_final_submit(b)]
        return subs[-1] if subs else None


class BoardAdapter(Adapter):
    """Board-style single-page forms: ``form#application_form``, ``job_application[...]``."""

    def matches(self, page: Page) -> bool:
        return any(f.name.startswith("job_application[") for f in page.fields)


class JobsPageAdapter(Adapter):
    """Single-page "jobs" forms: ``name``, ``urls[...]``, ``cards[...]``, ``eeo[...]``."""

    def matches(self, page: Page) -> bool:
        names = {f.name for f in page.fields}
        return any(n.startswith(("urls[", "cards[", "eeo[")) for n in names)


class GenericAdapter(Adapter):
    def matches(self, page: Page) -> bool:
        return True


GREENHOUSE = BoardAdapter(
    "board",
    field_overrides={
        r"^job_application\[first_name\]$": "first_name",
        r"^job_application\[last_name\]$": "last_name",
        r"^job_application\[email\]$": "email",
        r"^job_application\[phone\]$": "phone",
        r"^job_application\[location\]$": "location_city",
        r"^job_application\[resume\]$": "resume_upload",
        r"^job_application\[cover_letter\]$": "cover_letter_upload",
        r"^job_application\[educations\]\[\]\[school_name\]$": "school",
        r"^job_application\[educations\]\[\]\[degree\]$": "degree",
        r"^job_application\[educations\]\[\]\[discipline\]$": "discipline",
        r"^job_application\[educations\]\[\]\[end_date\]\[year\]$": "graduation_year",
        r"^job_application\[gender\]$": "eeo_gender",
        r"^job_application\[race\]$": "eeo_race",
        r"^job_application\[veteran_status\]$": "eeo_veteran",
        r"^job_application\[disability_status\]$": "eeo_disability",
        r"^job_application\[data_compliance\]": "consent_data",
    },
)
LEVER = JobsPageAdapter(
    "jobs-page",
    field_overrides={
        r"^name$": "full_name",
        r"^email$": "email",
        r"^phone$": "phone",
        r"^location$": "location_city",
        r"^org$": "current_company",
        r"^resume$": "resume_upload",
        r"^urls\[LinkedIn\]$": "linkedin_url",
        r"^urls\[GitHub\]$": "github_url",
        r"^urls\[(Portfolio|Other|Website)\]$": "portfolio_url",
        r"^comments$": "additional_info",
        r"^eeo\[gender\]$": "eeo_gender",
        r"^eeo\[race\]$": "eeo_race",
        r"^eeo\[veteran\]$": "eeo_veteran",
        r"^eeo\[disability\]": "eeo_disability",
        r"^eeo\[age\]$": "eeo_age",
    },
)
GENERIC = GenericAdapter("generic")

ADAPTERS: tuple[Adapter, ...] = (GREENHOUSE, LEVER, GENERIC)


def pick(page: Page) -> Adapter:
    return next(a for a in ADAPTERS if a.matches(page))


_CONFIRMED = re.compile(
    r"thank(s| you) for (your )?(applying|application|submitting)"
    r"|application (has been |was )?(received|submitted)"
    r"|we('ve| have) received your application"
    r"|successfully (submitted|applied)",
    re.I,
)


def confirmation(before: Page, after: Page) -> tuple[bool | None, str]:
    """After pressing submit: did the site confirm? ``True`` (with the sentence it showed),
    ``False`` when the same form is still there with errors (it refused the form), ``None`` when
    it can't be told."""
    m = _CONFIRMED.search(f"{after.title}\n{after.text}")
    if m:
        start = max(0, after.text.find(m.group(0)))
        return True, (after.text[start : start + 200].strip() or m.group(0))
    same_form = {f.ref for f in after.fields} == {f.ref for f in before.fields} and after.fields
    if same_form and after.url.split("#")[0] == before.url.split("#")[0]:
        return False, "; ".join(after.errors[:3]) or "The site kept the form open."
    return None, ""
