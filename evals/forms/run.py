"""Field-mapping accuracy on the mock application sites.

Run from backend/ with its virtual environment (needs Playwright's Chromium:
``python -m playwright install chromium``):

    python ../evals/forms/run.py            # rules and adapters (offline)
    python ../evals/forms/run.py --llm      # also the LLM fallback for unmapped fields

Reports accuracy with the adapters' known-name overrides and with rules alone (labels only),
so the adapters can't hide weak rules. The M6 target is >= 95% with adapters.
"""

import argparse
import asyncio
import functools
import http.server
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.browser.adapters import pick  # noqa: E402
from app.browser.formmodel import observe  # noqa: E402
from app.browser.mapping import map_field, rule_map  # noqa: E402

LABELS = Path(__file__).with_name("labels.yaml")
SITES = ROOT / "mock-sites"
REVEAL_STEPS = "() => document.querySelectorAll('[hidden]').forEach(e => e.hidden = false)"


@dataclass
class Result:
    page: str
    name: str
    want: str
    got: str
    got_rules_only: str
    mapped_by: str


def serve(directory: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(
        type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}),
        directory=str(directory),
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


async def evaluate(gateway: Any = None) -> list[Result]:
    from playwright.async_api import async_playwright

    labels: dict[str, dict[str, str]] = yaml.safe_load(LABELS.read_text(encoding="utf-8"))["pages"]
    server, base = serve(SITES)
    results: list[Result] = []
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            page = await browser.new_page()
            for path, truth in labels.items():
                await page.goto(f"{base}/{path}")
                await page.evaluate(REVEAL_STEPS)
                seen = await observe(page)
                adapter = pick(seen)
                by_name = {f.name: f for f in seen.fields}
                for name, want in truth.items():
                    f = by_name.get(name)
                    if f is None:
                        results.append(Result(path, name, want, "(not observed)", "-", "-"))
                        continue
                    m = await map_field(f, adapter.field_overrides, gateway)
                    results.append(
                        Result(path, name, want, m.key, rule_map(f).key, m.source)
                    )
                extra = [f.name for f in seen.fields if f.name not in truth]
                for name in extra:
                    results.append(Result(path, name, "(not labeled)", "?", "?", "extra"))
            await browser.close()
    finally:
        server.shutdown()
    return results


def summarize(results: list[Result]) -> tuple[float, float]:
    scored = [r for r in results if r.want != "(not labeled)"]
    acc = sum(r.got == r.want for r in scored) / len(scored)
    rules = sum(r.got_rules_only == r.want for r in scored) / len(scored)
    return acc, rules


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="use the LLM for unmapped fields")
    args = parser.parse_args()
    gateway = None
    if args.llm:
        from app.llm.gateway import build_gateway

        gateway = build_gateway()
    results = asyncio.run(evaluate(gateway))
    for r in results:
        if r.got != r.want or r.want == "(not labeled)":
            print(f"MISS {r.page} {r.name}: want {r.want}, got {r.got} (rules only: {r.got_rules_only})")
    acc, rules = summarize(results)
    n = len([r for r in results if r.want != "(not labeled)"])
    print(f"\n{n} fields  accuracy {acc:.1%}  (rules only, no adapter overrides: {rules:.1%})")
    return 0 if acc >= 0.95 else 1


if __name__ == "__main__":
    raise SystemExit(main())
