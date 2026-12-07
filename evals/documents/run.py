"""Run the fact-check adversarial set.

Run from backend/ with its virtual environment:

    python ../evals/documents/run.py

Every fabrication must be rejected (with the expected violation codes) and every faithful
rewording accepted. Exits 1 if any case fails. The unit tests run the same set.
"""

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.documents.factcheck import Claim, Context, Fact, check  # noqa: E402
from app.matching.taxonomy import get_taxonomy  # noqa: E402

CASES = Path(__file__).with_name("adversarial.yaml")


@dataclass
class Outcome:
    name: str
    expect: str
    codes: list[str]
    ok: bool


def load(path: Path = CASES) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data


def run(data: dict[str, Any]) -> list[Outcome]:
    facts = {f["id"]: Fact(f["id"], f["kind"], f.get("owner"), f["text"]) for f in data["facts"]}
    ctx = Context(
        facts=facts,
        taxonomy=get_taxonomy(),
        job_text=data["job_text"],
        allowed_names=data.get("allowed_names", ""),
    )
    out = []
    for c in data["cases"]:
        claim = Claim(c["text"], tuple(c.get("cites", [])), c.get("owner"), c.get("quote"))
        codes = sorted({v.code for v in check(claim, ctx)})
        if c["expect"] == "accept":
            ok = not codes
        else:
            ok = bool(codes) and set(c.get("codes", [])) <= set(codes)
        out.append(Outcome(c["name"], c["expect"], codes, ok))
    return out


def main() -> int:
    outcomes = run(load())
    for o in outcomes:
        mark = "ok  " if o.ok else "FAIL"
        print(f"{mark} {o.expect:<6} {o.name:<45} {', '.join(o.codes) or '-'}")
    rejected = [o for o in outcomes if o.expect == "reject"]
    accepted = [o for o in outcomes if o.expect == "accept"]
    print(
        f"\nfabrications rejected: {sum(o.ok for o in rejected)}/{len(rejected)}   "
        f"faithful lines accepted: {sum(o.ok for o in accepted)}/{len(accepted)}"
    )
    return 0 if all(o.ok for o in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
