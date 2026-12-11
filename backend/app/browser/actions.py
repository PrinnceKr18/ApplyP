"""The only things the agent can do to a page.

There is deliberately no general "click": the agent can fill a field, choose an option, attach
an approved document, and press a button the adapter recognises as *next step*. A button that
could submit the application can't be pressed here at all: submitting needs the user's
approval and a single-use token (M7).

Every request the browser makes is checked against the allowed hosts; anything else is
blocked inside the browser, so a page can't lead the agent to another site.
"""

from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

from app.browser.adapters import Adapter
from app.browser.formmodel import Button, FormField
from app.browser.resolve import Resolution


class ActionRefusedError(Exception):
    """The agent tried something it is not allowed to do."""


def host_allowed(url: str, allowed: Iterable[str]) -> bool:
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about"):
        return True
    if parts.scheme not in ("http", "https"):
        return False
    host = (parts.hostname or "").lower()
    return any(host == a or host.endswith("." + a) for a in allowed)


async def fence(context: Any, allowed: list[str], blocked: list[str] | None = None) -> None:
    """Block every request to a host outside ``allowed`` (Playwright ``BrowserContext``)."""

    async def handler(route: Any) -> None:
        url = route.request.url
        if host_allowed(url, allowed):
            await route.continue_()
        else:
            if blocked is not None:
                blocked.append(url[:200])
            await route.abort("blockedbyclient")

    await context.route("**/*", handler)


async def goto(page: Any, url: str, allowed: list[str]) -> None:
    if not host_allowed(url, allowed):
        raise ActionRefusedError(f"{urlsplit(url).hostname} is not an allowed site.")
    await page.goto(url, wait_until="domcontentloaded")


async def apply(page: Any, f: FormField, r: Resolution) -> None:
    """Put ``r.value`` into ``f``."""
    if r.status != "filled" or r.value is None:
        return
    if f.type == "file":
        await page.locator(f.locator).set_input_files(r.value)
    elif f.type == "select":
        await page.locator(f.locator).select_option(value=r.value)
    elif f.type == "radio":
        opt = next((o for o in f.options if o.value == r.value), None)
        if opt is None:
            raise ActionRefusedError(f"No option {r.value!r} in {f.label!r}")
        await page.locator(opt.locator).check()
    elif f.type in ("checkbox", "checkbox_group"):
        raise ActionRefusedError("The agent never ticks boxes.")
    else:
        await page.locator(f.locator).fill(r.value)


async def read_back(page: Any, f: FormField) -> str:
    """The field's value now, as it would be submitted."""
    loc = page.locator(f.locator)
    if f.type == "file":
        return str(await loc.evaluate("el => el.files.length"))
    if f.type == "radio":
        return str(
            await page.evaluate(
                "sel => { const c = [...document.querySelectorAll(sel)].find(i => i.checked);"
                " return c ? c.value : '' }",
                f.locator,
            )
        )
    if f.type == "select":
        return str(await loc.evaluate("el => el.value"))
    return str(await loc.input_value())


async def press_next(page: Any, adapter: Adapter, b: Button) -> None:
    if adapter.is_final_submit(b) or not adapter.is_next(b):
        raise ActionRefusedError(
            f"“{b.text}” may submit the application; the agent can't press it."
        )
    await page.locator(b.locator).click()
    await page.wait_for_load_state("domcontentloaded")
