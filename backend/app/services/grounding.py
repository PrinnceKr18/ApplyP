"""Checks that extracted resume values actually appear in the resume text.

An LLM structures the resume; this deterministic check decides what may be trusted. A value is
grounded when its normalized form occurs in the source text, or when nearly all of its words do.
Numbers are stricter: every number in a value (years, CGPA, metrics like "30%") must appear in
the source exactly, so an invented metric or date can never pass.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}
_WORD = re.compile(r"[a-z0-9][a-z0-9+#.]*[a-z0-9+#]|[a-z0-9]")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
STOPWORDS = frozenset(
    "a an and the of in on at to for with by from as or is was were be been i my our we "
    "using used use via into over under".split()
)
WORD_COVERAGE = 0.85


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_DASHES).translate(_QUOTES)
    return re.sub(r"\s+", " ", text).strip().casefold()


def _words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text) if w not in STOPWORDS]


def _numbers(text: str) -> set[str]:
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in _NUMBER.findall(text)}


class SourceText:
    def __init__(self, text: str) -> None:
        self.normalized = normalize(text)
        # Compare without spaces too: PDF extraction often breaks or merges words.
        self.compact = self.normalized.replace(" ", "")
        self.words = set(_words(self.normalized))
        self.numbers = _numbers(self.normalized)

    def grounds(self, value: str) -> tuple[bool, str]:
        v = normalize(value)
        if not v:
            return True, ""
        if v in self.normalized or v.replace(" ", "") in self.compact:
            return True, ""
        missing_numbers = _numbers(v) - self.numbers
        if missing_numbers:
            return False, f"number(s) not in resume: {', '.join(sorted(missing_numbers))}"
        words = _words(v)
        if not words:
            return False, "not found in resume"
        found = sum(1 for w in words if w in self.words)
        if found / len(words) >= WORD_COVERAGE:
            return True, ""
        return False, f"only {found}/{len(words)} words found in resume"


@dataclass(frozen=True)
class GroundingIssue:
    path: str
    value: str
    reason: str


def check(data: Any, source: SourceText, path: str = "") -> list[GroundingIssue]:
    """Walk extracted data (dicts/lists/strings/numbers) and report ungrounded values."""
    issues: list[GroundingIssue] = []
    if isinstance(data, dict):
        for key, value in data.items():
            issues += check(value, source, f"{path}.{key}" if path else key)
    elif isinstance(data, list):
        for i, value in enumerate(data):
            issues += check(value, source, f"{path}[{i}]")
    elif isinstance(data, bool) or data is None:
        pass
    elif isinstance(data, int | float):
        ok, reason = source.grounds(f"{data:g}" if isinstance(data, float) else str(data))
        if not ok:
            issues.append(GroundingIssue(path, str(data), reason))
    elif isinstance(data, str):
        ok, reason = source.grounds(data)
        if not ok:
            issues.append(GroundingIssue(path, data, reason))
    return issues
