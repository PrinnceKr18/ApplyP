"""Score requirement extraction against the labeled cases.

Run from backend/ with its virtual environment:

    python ../evals/requirements/run.py            # taxonomy extractor (offline)
    python ../evals/requirements/run.py --llm      # also the LLM extractor (uses your API key)

Skills are compared after mapping both sides to canonical taxonomy names. "Any" scores a skill
found at all, ignoring whether it was put under required or preferred.
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.matching.requirements import Requirements, llm_extract, taxonomy_extract  # noqa: E402
from app.matching.taxonomy import Taxonomy, get_taxonomy  # noqa: E402

CASES = Path(__file__).with_name("cases.yaml")


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, got: set[str], want: set[str]) -> None:
        self.tp += len(got & want)
        self.fp += len(got - want)
        self.fn += len(want - got)

    def prf(self) -> tuple[float, float, float]:
        p = self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0
        r = self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0
        f = 2 * p * r / (p + r) if p + r else 0.0
        return p, r, f


@dataclass
class Report:
    required: Counts = field(default_factory=Counts)
    preferred: Counts = field(default_factory=Counts)
    any: Counts = field(default_factory=Counts)
    years_ok: int = 0
    degrees_ok: int = 0
    n: int = 0
    notes: list[str] = field(default_factory=list)


def canon(skills: list[str], tax: Taxonomy) -> set[str]:
    return {tax.normalize_or_keep(s) for s in skills}


def grade(report: Report, case: dict, r: Requirements, tax: Taxonomy) -> None:
    want_req, want_pref = canon(case["required"], tax), canon(case["preferred"], tax)
    got_req, got_pref = canon(r.required_skills, tax), canon(r.preferred_skills, tax)
    want_pref -= want_req  # a skill both required and (via alias) preferred counts once
    report.required.add(got_req, want_req)
    report.preferred.add(got_pref, want_pref)
    report.any.add(got_req | got_pref, want_req | want_pref)
    report.years_ok += r.min_years == case["min_years"]
    report.degrees_ok += sorted(r.degree_levels) == sorted(case["degrees"])
    report.n += 1
    miss = (want_req | want_pref) - (got_req | got_pref)
    extra = (got_req | got_pref) - (want_req | want_pref)
    if miss or extra:
        report.notes.append(f"{case['id']}: missed {sorted(miss)} extra {sorted(extra)}")


def show(name: str, report: Report) -> None:
    print(f"\n== {name} ({report.n} cases) ==")
    for label, c in (
        ("required", report.required),
        ("preferred", report.preferred),
        ("any", report.any),
    ):
        p, r, f = c.prf()
        print(f"  {label:<10} precision {p:.2f}  recall {r:.2f}  F1 {f:.2f}")
    print(f"  min years exact  {report.years_ok}/{report.n}")
    print(f"  degrees exact    {report.degrees_ok}/{report.n}")
    for note in report.notes:
        print("   -", note)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="also run the LLM extractor")
    args = ap.parse_args()
    tax = get_taxonomy()
    cases = yaml.safe_load(CASES.read_text(encoding="utf-8"))["cases"]

    rep = Report()
    for case in cases:
        grade(rep, case, taxonomy_extract(case["text"], tax), tax)
    show("taxonomy extractor", rep)

    if args.llm:
        from app.llm.gateway import build_gateway

        gateway = build_gateway()
        rep = Report()
        for case in cases:
            r = await llm_extract(gateway, case["title"], "Example Co", case["text"], tax)
            grade(rep, case, r, tax)
        show("LLM extractor", rep)


if __name__ == "__main__":
    asyncio.run(main())
