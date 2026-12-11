"""What the agent knows about the page in front of it."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

OBSERVE_JS = (Path(__file__).with_name("observe.js")).read_text(encoding="utf-8")


@dataclass(frozen=True)
class Option:
    value: str
    label: str
    locator: str = ""  # radio/checkbox options only


@dataclass
class FormField:
    # text, email, tel, url, number, textarea, select, radio, checkbox, checkbox_group, file
    type: str
    name: str
    id: str
    label: str
    label_from: str  # label | placeholder | title | group | none
    placeholder: str
    required: bool
    options: list[Option]
    help: str
    section: str
    locator: str
    value: str

    @property
    def ref(self) -> str:
        """Stable identity across observations: the name, else the locator."""
        return self.name or self.locator

    def describe(self) -> str:
        """Everything a mapper may read about the field (not its current value)."""
        bits = [self.label, self.placeholder, self.help]
        return " ".join(b for b in bits if b)


@dataclass(frozen=True)
class Button:
    text: str
    type: str
    in_form: bool
    locator: str


@dataclass
class Page:
    url: str
    title: str
    text: str
    fields: list[FormField]
    buttons: list[Button]
    frames: list[dict[str, str]] = field(default_factory=list)
    captcha_markers: list[str] = field(default_factory=list)
    password_fields: int = 0
    otp_fields: int = 0
    errors: list[str] = field(default_factory=list)


def parse(raw: dict[str, Any]) -> Page:
    return Page(
        url=raw["url"],
        title=raw.get("title", ""),
        text=raw.get("text", ""),
        fields=[
            FormField(
                type=f["type"],
                name=f.get("name", ""),
                id=f.get("id", ""),
                label=f.get("label", ""),
                label_from=f.get("label_from", "none"),
                placeholder=f.get("placeholder", ""),
                required=bool(f.get("required")),
                options=[
                    Option(o["value"], o["label"], o.get("locator", "")) for o in f["options"]
                ],
                help=f.get("help", ""),
                section=f.get("section", ""),
                locator=f["locator"],
                value=f.get("value", ""),
            )
            for f in raw.get("fields", [])
        ],
        buttons=[Button(b["text"], b["type"], b["in_form"], b["locator"]) for b in raw["buttons"]],
        frames=raw.get("frames", []),
        captcha_markers=raw.get("captcha_markers", []),
        password_fields=int(raw.get("password_fields", 0)),
        otp_fields=int(raw.get("otp_fields", 0)),
        errors=raw.get("errors", []),
    )


async def observe(page: Any) -> Page:
    """Read the current page (a Playwright ``Page``)."""
    return parse(await page.evaluate(OBSERVE_JS))
