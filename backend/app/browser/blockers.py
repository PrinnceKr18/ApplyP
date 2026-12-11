"""Pages the agent must not get past by itself: CAPTCHA, login walls, one-time codes.

When one is found the run pauses and the user handles it in the live browser view. The agent
never tries to solve, bypass or fill these.
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.browser.formmodel import Page

Reason = Literal["captcha", "login", "mfa"]

_CAPTCHA_FRAME = re.compile(r"recaptcha|hcaptcha|turnstile|challenges\.cloudflare|captcha", re.I)
_CAPTCHA_TEXT = re.compile(
    r"i'?m not a robot|verify (that )?you are (a )?human|complete the (security )?check"
    r"|prove you'?re (not a robot|human)",
    re.I,
)
_MFA_TEXT = re.compile(
    r"(verification|security|one[- ]time|6-digit|six-digit) code|enter the code|two-factor"
    r"|2fa\b|authenticator app|\botp\b",
    re.I,
)
_LOGIN_TEXT = re.compile(r"\bsign in\b|\blog ?in\b|create an account|forgot (your )?password", re.I)


@dataclass(frozen=True)
class Blocker:
    reason: Reason
    detail: str


def detect(page: Page) -> Blocker | None:
    frames = [f for f in page.frames if _CAPTCHA_FRAME.search(f"{f['title']} {f['src']}")]
    if frames or page.captcha_markers:
        what = frames[0]["title"] or frames[0]["src"] if frames else page.captcha_markers[0]
        return Blocker("captcha", f"A CAPTCHA is on the page ({what}).")
    if _CAPTCHA_TEXT.search(page.text):
        return Blocker("captcha", "The page asks you to prove you are human.")
    if page.otp_fields or (_MFA_TEXT.search(page.text) and len(page.fields) <= 3):
        return Blocker("mfa", "The site asks for a one-time verification code.")
    if page.password_fields and (_LOGIN_TEXT.search(page.text) or len(page.fields) <= 4):
        return Blocker("login", "The site asks you to sign in.")
    return None
