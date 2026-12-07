"""Skills taxonomy: one canonical name per skill, and every alias that maps to it."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings


def _key(value: str) -> str:
    return " ".join(value.lower().replace("_", " ").split()).strip(" .,;:")


SOFT_SKILLS = "soft_skills"


@dataclass(frozen=True)
class Taxonomy:
    version: int
    canonical: dict[str, str]  # key (lower-case alias or name) -> canonical name
    category: dict[str, str]  # canonical name -> category
    _patterns: tuple[tuple[re.Pattern[str], str], ...]

    def normalize(self, name: str) -> str | None:
        """Canonical name for a skill name, or None if the taxonomy doesn't know it."""
        return self.canonical.get(_key(name))

    def is_soft_skill(self, name: str) -> bool:
        """True for soft skills ("Communication", "strong communication skills")."""
        known = self.normalize(name)
        found = {known} if known else self.find(name)
        return bool(found) and all(self.category.get(s) == SOFT_SKILLS for s in found)

    def normalize_or_keep(self, name: str) -> str:
        """Canonical name if known, else the cleaned original (matched by exact text)."""
        return self.normalize(name) or " ".join(name.split())

    def find(self, text: str) -> set[str]:
        """Canonical skills mentioned anywhere in ``text``."""
        found: set[str] = set()
        claimed: list[tuple[int, int]] = []
        # Longest aliases first; text already claimed ("React Native") isn't matched again
        # by a shorter alias inside it ("React").
        for pattern, canonical in self._patterns:
            for m in pattern.finditer(text):
                start, end = m.span()
                if any(start < e and s < end for s, e in claimed):
                    continue
                claimed.append((start, end))
                found.add(canonical)
        return found


def _pattern(alias: str) -> re.Pattern[str]:
    body = r"[\s\-]+".join(re.escape(part) for part in alias.split())
    # Not glued to other word characters; a trailing full stop ends a sentence ("Python.").
    return re.compile(rf"(?<![\w+#.]){body}(?![\w+#]|\.\w)", re.IGNORECASE)


def build(data: dict[str, Any]) -> Taxonomy:
    canonical: dict[str, str] = {}
    category: dict[str, str] = {}
    patterns: list[tuple[re.Pattern[str], str]] = []
    for cat, skills in (data.get("categories") or {}).items():
        for name, aliases in (skills or {}).items():
            name = str(name)
            category[name] = cat
            for alias in [name, *[str(a) for a in aliases or []]]:
                key = _key(alias)
                if key in canonical and canonical[key] != name:
                    raise ValueError(f"'{alias}' maps to both {canonical[key]} and {name}")
                canonical[key] = name
                # One- or two-letter names ("Go", "R", "C") are ordinary words in text: they
                # normalize when entered as a skill, but are found in text only by aliases.
                if alias == name and re.fullmatch(r"[A-Za-z]{1,2}", name):
                    continue
                patterns.append((_pattern(alias), name))
    patterns.sort(key=lambda p: -len(p[0].pattern))
    return Taxonomy(int(data.get("version", 1)), canonical, category, tuple(patterns))


def taxonomy_file() -> Path:
    configured = get_settings().skills_taxonomy_file
    if configured:
        return Path(configured)
    for candidate in (Path("config/skills_taxonomy.yaml"), Path("../config/skills_taxonomy.yaml")):
        if candidate.exists():
            return candidate
    return Path(__file__).parents[3] / "config" / "skills_taxonomy.yaml"


@lru_cache
def get_taxonomy() -> Taxonomy:
    return build(yaml.safe_load(taxonomy_file().read_text(encoding="utf-8")))
