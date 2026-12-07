"""Deterministic fact check for generated text.

Every claim (a resume line, a cover-letter sentence, an answer sentence) must cite facts from
the candidate's own profile, or, for statements about the job, quote the job posting exactly.
Whatever the claim states that could be invented must be found in what it cites:

- numbers (years, percentages, counts, scores);
- technologies and skills (through the taxonomy);
- proper nouns and acronyms (companies, products, places, institutions);
- degrees.

The check can reject a correct claim that rewords too freely; it must never accept a claim
that adds something the sources don't say. A rejected claim is regenerated once, then dropped,
and every rejection is reported to the user.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.matching.requirements import degree_levels_in
from app.matching.taxonomy import Taxonomy

# Ordinary words that may start a sentence in a resume, letter or answer without being a
# name. A capitalized word that isn't here, and isn't in the cited text, counts as a name.
_COMMON_STARTS = frozenset(
    """
    a an the this that these those i i'm i've i'd my me we our us you your it its they their
    he she his her there here what which who when where why how if as at by for from in into
    of on onto to with within without about across after against along also although and
    any around because before being besides beyond both but during each either even every
    few further however just many more most much no nor not now only or other over own same
    so some such than then though through throughout together too under until up upon very
    via while yet all another both once since
    achieved adapted added analysed analyzed applied architected assisted automated balanced
    boosted built calculated collaborated completed composed configured conducted contributed
    converted coordinated created cut debugged decreased defined delivered deployed designed
    developed devised documented doubled drove eliminated enabled engineered enhanced
    established evaluated expanded experimented explored extended extracted facilitated fixed
    gathered generated grew guided handled helped identified implemented improved increased
    initiated integrated introduced investigated launched led learned learnt made maintained managed
    mentored migrated modelled modeled monitored optimised optimized organised organized owned
    participated performed piloted planned prepared presented processed produced profiled
    programmed prototyped published raised ran rebuilt received reduced refactored released
    replaced researched resolved restructured reviewed revamped rewrote saved scaled scraped
    secured selected served set shipped simplified solved spearheaded standardised
    standardized streamlined strengthened structured studied supported tested trained
    transformed tuned upgraded used utilised utilized validated visualised visualized won wrote
    working work works worked building develop developing design designing create creating lead
    leading manage managing use using apply applying contribute contributing learn learning
    currently recently previously additionally furthermore moreover overall today first second
    third finally then next beyond outside alongside
    am is are was were be been have has had do does did can could will would shall should may
    might must
    dear sincerely regards thank thanks hello hi yes yes, no,
    experience experienced skills skill project projects internship intern role team teams
    passionate interested excited keen eager motivated familiar proficient comfortable strong
    hands-on hands end-to-end full-time part-time remote onsite hybrid
    """.split()
)

# Digits, also with a multiplier suffix ("3x", "10k", "2M").
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?:(?=[xXkKmM]\b)|(?!\w))")
# A word with an upper-case letter: "Google", "IIT", "iPhone", "GPT-4", "B.Tech".
_CAPITALIZED = re.compile(r"(?<![\w])[A-Za-z][\w.&+#'-]*[A-Za-z0-9+#]|(?<![\w])[A-Z](?![\w])")
_SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s+|\n\s*|[\"“(]\s*)$")
_WS = re.compile(r"\s+")


@dataclass(frozen=True)
class Fact:
    id: str
    kind: str
    owner_id: str | None
    text: str
    structured: dict[str, Any] = field(default_factory=dict)

    def source_text(self) -> str:
        """The fact and the context it carries (role, organization, technologies...)."""
        extra = json.dumps(self.structured, ensure_ascii=False, default=str)
        return f"{self.text}\n{extra}"


@dataclass(frozen=True)
class Claim:
    text: str
    fact_ids: tuple[str, ...] = ()
    owner_id: str | None = None  # the experience/project entry this line is listed under
    job_quote: str | None = None  # exact words from the job posting, for claims about the job


@dataclass(frozen=True)
class Violation:
    code: str
    message: str


@dataclass(frozen=True)
class Context:
    facts: dict[str, Fact]
    taxonomy: Taxonomy
    job_text: str = ""
    # Names the text may always use: the job title and company in a cover letter.
    allowed_names: str = ""


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().casefold()


# Numbers written as words count as numbers: "five teams" must be backed like "5 teams".
# ("one" is left out: "one of the", "one-page" are too common to mean a count.)
_NUMBER_WORDS = {
    w: str(i)
    for i, w in enumerate(
        "zero _ two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
    if w != "_"
} | {
    "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
    "eighty": "80", "ninety": "90", "dozen": "12", "dozens": "dozens", "hundred": "hundred",
    "hundreds": "hundreds", "thousand": "thousand", "thousands": "thousands",
    "million": "million", "millions": "millions", "lakh": "lakh", "lakhs": "lakh",
    "crore": "crore", "crores": "crore", "billion": "billion", "twice": "2", "double": "2",
    "doubled": "2", "triple": "3", "tripled": "3",
}  # fmt: skip
_NUMBER_WORD = re.compile(r"(?<![\w-])(" + "|".join(_NUMBER_WORDS) + r")(?![\w-])", re.I)


def _numbers(text: str) -> set[str]:
    found = {n.replace(",", "") for n in _NUMBER.findall(text)}
    found |= {_NUMBER_WORDS[w.casefold()] for w in _NUMBER_WORD.findall(text)}
    return found


def _names(text: str) -> set[str]:
    """Words that look like names: capitalized words not at a sentence start, and acronyms
    or mixed-case words anywhere. Common sentence openers are ignored."""
    out: set[str] = set()
    for m in _CAPITALIZED.finditer(text):
        word = re.sub(r"['’]s$", "", m.group(0)).rstrip(".'-")  # "Druva's" -> "Druva"
        if not any(c.isupper() for c in word):
            continue
        at_start = bool(_SENTENCE_START.search(text[: m.start()]))
        distinctive = sum(c.isupper() for c in word) > 1 or any(c.isdigit() for c in word)
        if at_start and not distinctive and word.casefold() in _COMMON_STARTS:
            continue
        if word.casefold() in {"i", "i'm", "i've", "i'd"}:
            continue
        out.add(word)
    return out


def check(claim: Claim, ctx: Context) -> list[Violation]:
    """All the ways ``claim`` goes beyond its sources (empty when it is supported)."""
    v: list[Violation] = []
    text = claim.text.strip()
    if not text:
        return [Violation("empty", "The line is empty.")]
    if not claim.fact_ids and not claim.job_quote:
        return [Violation("uncited", "It cites no profile fact and quotes nothing from the job.")]

    cited: list[Fact] = []
    for fid in claim.fact_ids:
        fact = ctx.facts.get(fid)
        if fact is None:
            v.append(
                Violation("unknown_fact", f"It cites a fact that isn't in your profile ({fid}).")
            )
        else:
            cited.append(fact)

    if claim.owner_id is not None and claim.fact_ids:
        entry_facts = [f for f in cited if f.owner_id is not None]
        if not any(f.owner_id == claim.owner_id for f in entry_facts) or any(
            f.owner_id != claim.owner_id
            for f in entry_facts
            if f.kind in ("experience_bullet", "project_description", "project_outcome")
        ):
            v.append(
                Violation(
                    "wrong_entry",
                    "It is listed under one job or project but cites facts from another.",
                )
            )

    quote = ""
    if claim.job_quote:
        quote = claim.job_quote.strip()
        if not quote or _norm(quote) not in _norm(ctx.job_text):
            v.append(Violation("quote_not_in_job", "The quoted job text isn't in the posting."))
            quote = ""

    fact_source = "\n".join(f.source_text() for f in cited)
    # Facts back claims about the candidate; a quote backs only a claim about the job, so a
    # sentence that cites facts can't borrow skills or numbers from the posting.
    source = fact_source if cited else quote
    names_source = "\n".join([fact_source, quote, ctx.allowed_names])

    missing_numbers = sorted(_numbers(text) - _numbers(source))
    if missing_numbers:
        v.append(
            Violation(
                "unsupported_number",
                f"{', '.join(missing_numbers)} isn't in what it cites.",
            )
        )

    claimed_skills = ctx.taxonomy.find(text)
    supported_skills = ctx.taxonomy.find(source)
    extra_skills = sorted(s for s in claimed_skills - supported_skills)
    if extra_skills:
        v.append(
            Violation(
                "unsupported_skill",
                f"{', '.join(extra_skills)} isn't in what it cites.",
            )
        )

    names_lower = _norm(names_source)
    unknown_names = sorted(
        n for n in _names(text) if not _name_in(n, names_lower) and not _is_skill(n, ctx)
    )
    if unknown_names:
        v.append(
            Violation(
                "unsupported_name",
                f"{', '.join(unknown_names)} isn't in what it cites.",
            )
        )

    extra_degrees = sorted(set(degree_levels_in(text)) - set(degree_levels_in(source)))
    if extra_degrees:
        v.append(
            Violation(
                "unsupported_degree",
                f"It mentions a {', '.join(extra_degrees)} degree that it doesn't cite.",
            )
        )
    return v


def _name_in(name: str, source_lower: str) -> bool:
    """The name is in the sources, also as the plural of one ("APIs" for "API")."""

    def has(word: str) -> bool:
        return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", source_lower) is not None

    n = name.casefold()
    return has(n) or (n.endswith("s") and len(n) > 2 and has(n[:-1]))


def _is_skill(word: str, ctx: Context) -> bool:
    """A name that is a skill is judged by the skill check instead (e.g. "REST")."""
    return bool(ctx.taxonomy.find(word))
