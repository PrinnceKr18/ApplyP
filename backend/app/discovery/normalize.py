"""Turning postings from any source into one normalized shape, and the keys used to dedupe them.

Everything here is deterministic and offline, so it is fully unit-tested.
"""

import hashlib
import html
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import nh3

RemoteType = Literal["onsite", "hybrid", "remote", "unknown"]
EmploymentType = Literal["full_time", "internship", "contract", "part_time", "temporary", "unknown"]


@dataclass
class NormalizedJob:
    """One posting from one source, in ApplyP's shape. Produced by every connector."""

    connector: str
    source_job_id: str
    company_name: str
    title: str
    source_url: str
    apply_url: str | None
    location_raw: str
    locations: list[str]
    remote_type: RemoteType
    employment_type: EmploymentType
    description_html: str | None  # already sanitized
    description_text: str
    posted_at: datetime | None
    raw: dict[str, Any] = field(default_factory=dict)
    experience_min: int | None = None
    experience_max: int | None = None

    def __post_init__(self) -> None:
        self.title = clip(self.title, 300)
        self.company_name = clip(self.company_name, 300)
        self.location_raw = clip(self.location_raw, 500)
        self.source_url = canonical_url(self.source_url)
        if self.experience_min is None and self.experience_max is None:
            self.experience_min, self.experience_max = parse_experience(self.description_text)

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.company_name, self.title, self.locations or [self.location_raw])

    @property
    def content_hash(self) -> str:
        data = asdict(self)
        data.pop("raw")
        blob = json.dumps(data, sort_keys=True, default=str, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def clip(value: str, limit: int) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


# ---------- HTML ----------

_ALLOWED_TAGS = {
    "p", "br", "ul", "ol", "li", "strong", "b", "em", "i", "u", "h2", "h3", "h4", "h5",
    "blockquote", "a", "div", "span",
}  # fmt: skip


def sanitize_html(raw: str | None, *, escaped: bool = False) -> str | None:
    """Allow-list sanitize. ``escaped`` is for sources that HTML-escape their HTML (Greenhouse)."""
    if not raw:
        return None
    if escaped:
        raw = html.unescape(raw)
    cleaned = nh3.clean(
        raw,
        tags=_ALLOWED_TAGS,
        attributes={"a": {"href"}},
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer nofollow",
    )
    return cleaned.strip() or None


_BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------- locations ----------

_CITY_ALIASES = {
    "bangalore": "bengaluru",
    "gurgaon": "gurugram",
    "bombay": "mumbai",
    "madras": "chennai",
    "calcutta": "kolkata",
    "new delhi": "delhi",
    "trivandrum": "thiruvananthapuram",
}


def split_locations(value: str) -> list[str]:
    """'Bengaluru; Pune | Remote' -> ['Bengaluru', 'Pune', 'Remote'] (order kept, no dupes)."""
    parts = re.split(r"\s*(?:;|\||/| or )\s*", value)
    seen: dict[str, str] = {}
    for p in parts:
        p = clip(p.strip(" ,-"), 200)
        if p and p.lower() not in seen:
            seen[p.lower()] = p
    return list(seen.values())


def normalize_location(value: str) -> str:
    v = re.sub(r"[^a-z0-9 ]", " ", value.lower())
    v = " ".join(v.split())
    for old, new in _CITY_ALIASES.items():
        v = re.sub(rf"\b{old}\b", new, v)
    return v


# Postings often name only the city. Searching "India" should still find them.
_INDIAN_CITIES = (
    "bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "chennai", "delhi", "new delhi",
    "gurugram", "gurgaon", "noida", "kolkata", "ahmedabad", "jaipur", "kochi", "coimbatore",
    "indore", "chandigarh", "thiruvananthapuram", "trivandrum", "mysuru", "mysore", "nagpur",
    "bhubaneswar", "vadodara", "lucknow", "visakhapatnam", "goa",
)  # fmt: skip


def location_search_terms(query: str) -> list[str]:
    """A location filter matches the text and its alias: 'Bangalore' also finds 'Bengaluru',
    and 'India' also finds postings that name only an Indian city."""
    q = query.strip().lower()
    terms = {q}
    if q in ("india", "in"):
        terms = {"india", *_INDIAN_CITIES}
    for old, new in _CITY_ALIASES.items():
        if q == old:
            terms.add(new)
        if q == new:
            terms.add(old)
    return sorted(terms)


def remote_type_from_text(*values: str | None) -> RemoteType:
    """Only for sources with no structured field. Says 'unknown' rather than guessing on-site."""
    text = " ".join(v for v in values if v).lower()
    if re.search(r"\bhybrid\b", text):
        return "hybrid"
    if re.search(r"\b(remote|work from home|wfh)\b", text):
        return "remote"
    return "unknown"


def employment_type_from_text(value: str | None) -> EmploymentType:
    v = (value or "").lower().replace("-", " ").replace("_", " ")
    if re.search(r"\bintern(ship)?\b", v):
        return "internship"
    if "part time" in v or "parttime" in v:
        return "part_time"
    if "full time" in v or "fulltime" in v or "permanent" in v:
        return "full_time"
    if "contract" in v or "freelance" in v:
        return "contract"
    if "temporary" in v or "temp" == v.strip():
        return "temporary"
    return "unknown"


# ---------- experience ----------

_YEARS = r"(?:years?|yrs?)"
_EXPERIENCE_PATTERNS = [
    re.compile(rf"\b(\d{{1,2}})\s*(?:-|–|—|to)\s*(\d{{1,2}})\s*\+?\s*{_YEARS}", re.I),
    re.compile(rf"\b(\d{{1,2}})\s*\+\s*{_YEARS}", re.I),
    re.compile(rf"\b(?:minimum|min\.?|at least)\s*(?:of\s*)?(\d{{1,2}})\s*{_YEARS}", re.I),
    re.compile(rf"\b(\d{{1,2}})\s*{_YEARS}\s*(?:of\s*)?(?:\w+\s+){{0,3}}experience", re.I),
]


def parse_experience(text: str) -> tuple[int | None, int | None]:
    """First explicit years-of-experience statement in the description, else (None, None).

    A heuristic for filtering; M4's requirement extraction replaces it with a checked value.
    """
    for pattern in _EXPERIENCE_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        low = int(m.group(1))
        high = int(m.group(2)) if m.lastindex and m.lastindex >= 2 else None
        if low > 30 or (high is not None and (high > 40 or high < low)):
            continue
        return low, high
    return None, None


# ---------- dedup keys ----------

_COMPANY_SUFFIXES = re.compile(
    r"\b(private|pvt|limited|ltd|inc|incorporated|llc|llp|corp|corporation|co|gmbh|plc)\b\.?"
)
_TITLE_SYNONYMS = {
    "sr": "senior",
    "snr": "senior",
    "jr": "junior",
    "mgr": "manager",
    "engg": "engineer",
    "eng": "engineer",
    "dev": "developer",
    "ii": "2",
    "iii": "3",
    "iv": "4",
}
_TITLE_STOPWORDS = {"a", "an", "the", "and", "of", "for", "to", "in", "at", "with"}


def normalize_company(name: str) -> str:
    v = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    v = _COMPANY_SUFFIXES.sub(" ", v)
    return " ".join(v.split()) or name.strip().lower()


def normalize_title(title: str) -> str:
    tokens = re.sub(r"[^a-z0-9+#]", " ", title.lower()).split()
    out = [_TITLE_SYNONYMS.get(t, t) for t in tokens if t not in _TITLE_STOPWORDS]
    return " ".join(out)


def fingerprint(company: str, title: str, locations: list[str]) -> str:
    first = normalize_location(locations[0]) if locations else ""
    key = f"{normalize_company(company)}|{normalize_title(title)}|{first}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


_TRACKING_PARAMS = re.compile(
    r"^(utm_.*|gh_src|gh_jid_src|lever-source.*|lever-origin|source|src|ref|referrer|"
    r"fbclid|gclid|mc_cid|mc_eid|trk|trackingid|refid)$",
    re.I,
)


def canonical_url(url: str) -> str:
    """Lower-case host, no fragment, no tracking parameters, no trailing slash."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not _TRACKING_PARAMS.match(k)]  # fmt: skip
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))


def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
