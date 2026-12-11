"""M6 browser agent: mapping rules, the fill policy, blockers, buttons and the host fence.
No browser needed (pages are built by hand)."""

from typing import Any

import pytest

from app.browser import blockers
from app.browser.actions import host_allowed
from app.browser.adapters import GENERIC, GREENHOUSE, LEVER, pick
from app.browser.formmodel import Button, FormField, Option, Page
from app.browser.mapping import rule_map
from app.browser.resolve import Context, Drafted, choose_option, profile_value, resolve
from app.documents.questions import BankEntry
from app.schemas.profile import CandidateProfile


def _f(
    label: str,
    type: str = "text",
    *,
    name: str = "",
    required: bool = False,
    options: list[tuple[str, str]] | None = None,
    label_from: str = "label",
) -> FormField:
    return FormField(
        type=type, name=name or label.lower().replace(" ", "_")[:20], id="", label=label,
        label_from=label_from, placeholder="", required=required,
        options=[Option(v, lbl, f"#o{i}") for i, (v, lbl) in enumerate(options or [])],
        help="", section="", locator=f"[name='{name or label}']", value="",
    )  # fmt: skip


def _page(**kw: Any) -> Page:
    base: dict[str, Any] = {
        "url": "http://mock/x",
        "title": "t",
        "text": "",
        "fields": [],
        "buttons": [],
    }
    base.update(kw)
    return Page(**base)


PROFILE = CandidateProfile.model_validate(
    {
        "personal": {
            "full_name": "Asha Verma",
            "email": "asha@example.com",
            "phone": "9876543210",
            "current_location": "Pune",
            "github_url": "https://github.com/asha",
        },
        "education": [
            {"degree": "B.Tech", "branch": "CSE", "institution": "Example Institute",
             "graduation_year": 2026, "cgpa": 8.4}
        ],
        "skills": {"programming_languages": ["Python", "Java"]},
    }
)  # fmt: skip


# ---------- mapping rules ----------


@pytest.mark.parametrize(
    ("label", "type", "key"),
    [
        ("First Name *", "text", "first_name"),
        ("Expected CTC (in LPA)", "text", "expected_ctc"),
        ("Current CTC (LPA)", "text", "current_ctc"),
        ("Will you now or in the future require visa sponsorship?", "select", "visa_sponsorship"),
        ("Are you legally authorized to work in India?", "select", "work_authorization"),
        ("Resume/CV", "file", "resume_upload"),
        ("Cover Letter", "file", "cover_letter_upload"),
        ("Cover letter", "textarea", "cover_letter_text"),
        ("I declare that the information given above is true", "checkbox", "declaration"),
        ("Year of passing", "number", "graduation_year"),
        ("Highest qualification", "select", "degree"),
        ("Why do you want to join Acme Labs?", "textarea", "motivation_question"),
        ("Which cricket team do you support?", "text", "free_text_question"),
        ("Gender", "select", "eeo_gender"),
        ("Date of birth", "text", "date_of_birth"),
        ("Hobby", "text", "unknown"),
    ],
)
def test_rule_map(label: str, type: str, key: str) -> None:
    assert rule_map(_f(label, type)).key == key


def test_a_file_input_is_only_ever_a_document_and_overrides_win() -> None:
    assert rule_map(_f("Email", "file")).key == "unknown"
    f = _f("Something odd", name="job_application[first_name]")
    m = rule_map(f, GREENHOUSE.field_overrides)
    assert (m.key, m.source) == ("first_name", "adapter")
    # Falls back to the field's name when the label says nothing.
    assert rule_map(_f("", name="emailAddr")).key == "email"


# ---------- the fill policy ----------


async def test_profile_fields_and_options() -> None:
    ctx = Context(profile=PROFILE)
    r = await resolve(_f("First name"), "first_name", ctx)
    assert (r.status, r.value, r.source) == ("filled", "Asha", "profile")
    assert (await resolve(_f("Last name"), "last_name", ctx)).value == "Verma"
    degree = _f(
        "Degree",
        "select",
        options=[("", "Select..."), ("3", "Bachelor's Degree"), ("4", "Master's Degree")],
    )
    r = await resolve(degree, "degree", ctx)
    assert (r.value, r.display) == ("3", "Bachelor's Degree")
    # GitHub stands in for a portfolio link; a missing optional value is skipped, not guessed.
    assert (await resolve(_f("Portfolio"), "portfolio_url", ctx)).value == "https://github.com/asha"
    r = await resolve(_f("LinkedIn"), "linkedin_url", ctx)
    assert r.status == "skipped" and r.value is None
    r = await resolve(_f("LinkedIn", required=True), "linkedin_url", ctx)
    assert r.status == "needs_user"


@pytest.mark.parametrize(
    "key",
    ["work_authorization", "visa_sponsorship", "eeo_gender", "eeo_disability", "criminal_record",
     "reservation_category", "date_of_birth"],
)  # fmt: skip
async def test_sensitive_fields_are_never_filled_by_the_agent(key: str) -> None:
    # Even with a saved answer in the bank for the very same question.
    bank = [BankEntry("1", "Gender", "demographic", "Female")]
    ctx = Context(profile=PROFILE, bank=bank)
    for required in (False, True):
        r = await resolve(
            _f("Gender", "select", required=required, options=[("f", "Female")]), key, ctx
        )
        assert r.value is None and r.status == ("needs_user" if required else "left_for_user")
    # The user's own answer for this application is used.
    ctx.user_answers = {"gender": "Female"}
    r = await resolve(_f("Gender", "select", name="gender", options=[("f", "Female")]), key, ctx)
    assert (r.status, r.value, r.source) == ("filled", "f", "user")


async def test_consent_boxes_are_ticked_only_by_the_users_own_choice() -> None:
    nobody = Context(profile=PROFILE)
    for key in ("consent_data", "declaration"):
        r = await resolve(_f("I agree", "checkbox", name="consent"), key, nobody)
        assert r.status == "left_for_user" and r.value is None
        r = await resolve(_f("I agree", "checkbox", name="consent", required=True), key, nobody)
        assert r.status == "needs_user" and r.value is None  # pauses to ask
    ticked = Context(profile=PROFILE, user_answers={"consent": "yes"})
    r = await resolve(
        _f("I agree", "checkbox", name="consent", required=True), "declaration", ticked
    )
    assert (r.status, r.value, r.source) == ("filled", "on", "user")
    declined = Context(profile=PROFILE, user_answers={"consent": "no"})
    r = await resolve(
        _f("I agree", "checkbox", name="consent", required=True), "declaration", declined
    )
    assert r.status == "needs_user" and r.value is None


async def test_the_agent_cannot_tick_a_box_on_its_own() -> None:
    from app.browser import actions
    from app.browser.resolve import Resolution

    box = _f("I agree", "checkbox", name="consent")
    for source in ("profile", "ai", "answer_bank", "none"):
        r = Resolution(box.ref, "consent_data", "consent", "filled", "on", source=source)  # type: ignore[arg-type]
        with pytest.raises(actions.ActionRefusedError):
            await actions.apply(None, box, r)


async def test_salary_and_notice_come_only_from_the_answer_bank() -> None:
    ctx = Context(profile=PROFILE)
    r = await resolve(_f("Expected CTC (LPA)", required=True), "expected_ctc", ctx)
    assert r.status == "needs_user" and r.value is None
    ctx.bank = [BankEntry("1", "Expected CTC (LPA)", "salary", "6")]
    r = await resolve(_f("Expected CTC (LPA)", required=True), "expected_ctc", ctx)
    assert (r.status, r.value, r.source) == ("filled", "6", "answer_bank")
    # A saved answer that matches no option is not forced into one.
    ctx.bank = [BankEntry("2", "Notice period", "notice_availability", "about a month")]
    notice = _f(
        "Notice period",
        "select",
        options=[("", "Select"), ("Immediate", "Immediate"), ("30", "30 days")],
    )
    r = await resolve(notice, "notice_period", ctx)
    assert r.status == "skipped" or r.status == "needs_user"
    assert r.value is None


async def test_documents_only_when_approved() -> None:
    ctx = Context(profile=PROFILE)
    r = await resolve(_f("Resume", "file", required=True), "resume_upload", ctx)
    assert r.status == "needs_user" and "Approve" in r.note
    ctx.documents = {"resume": "/x/resume.pdf"}
    r = await resolve(_f("Resume", "file", required=True), "resume_upload", ctx)
    assert (r.status, r.value, r.source) == ("filled", "/x/resume.pdf", "document")
    r = await resolve(_f("Cover letter", "file"), "cover_letter_upload", ctx)
    assert r.status == "skipped"


async def test_questions_are_drafted_or_left_for_the_user() -> None:
    async def drafter(q: str) -> Drafted | None:
        return Drafted("I built a chat app.", ["f1"]) if "project" in q else None

    ctx = Context(profile=PROFILE, drafter=drafter)
    r = await resolve(_f("Describe a project", "textarea"), "project_question", ctx)
    assert (r.status, r.value, r.source, r.fact_ids) == (
        "filled",
        "I built a chat app.",
        "ai",
        ["f1"],
    )
    r = await resolve(_f("Which team do you support?", required=True), "free_text_question", ctx)
    assert r.status == "needs_user"
    r = await resolve(_f("Hobby", required=True), "unknown", ctx)
    assert r.status == "needs_user" and r.value is None


def test_the_default_country_is_not_a_city() -> None:
    p = PROFILE.model_copy(deep=True)
    p.personal.current_location = "India"  # the profile's default, never given by the user
    assert profile_value("location_city", p) is None
    assert profile_value("location_city", PROFILE) == "Pune"


def test_choose_option() -> None:
    opts = [
        Option("", "Select"),
        Option("btech", "B.Tech / B.E."),
        Option("mtech", "M.Tech / M.E."),
        Option("bsc", "B.Sc"),
    ]
    assert choose_option(opts, "B.Tech", "degree") == opts[1]
    assert choose_option(opts, "PhD", "degree") is None
    yn = [Option("1", "Yes"), Option("0", "No")]
    assert choose_option(yn, "Yes, I can relocate") == yn[0]
    assert choose_option(yn, "maybe") is None


# ---------- blockers ----------


def test_blockers() -> None:
    form = [_f("First name"), _f("Email"), _f("Phone"), _f("City"), _f("Resume", "file")]
    assert blockers.detect(_page(fields=form)) is None
    captcha = _page(fields=form, frames=[{"title": "reCAPTCHA", "src": "/x"}])
    assert blockers.detect(captcha).reason == "captcha"  # type: ignore[union-attr]
    assert blockers.detect(_page(fields=form, captcha_markers=[".h-captcha"])).reason == "captcha"  # type: ignore[union-attr]
    login = _page(
        fields=[_f("Email"), _f("Password")], password_fields=1, text="Sign in to continue"
    )
    assert blockers.detect(login).reason == "login"  # type: ignore[union-attr]
    otp = _page(fields=[_f("Code")], otp_fields=1)
    assert blockers.detect(otp).reason == "mfa"  # type: ignore[union-attr]
    mfa_text = _page(fields=[_f("Code")], text="Enter the 6-digit verification code we sent")
    assert blockers.detect(mfa_text).reason == "mfa"  # type: ignore[union-attr]


# ---------- buttons and adapters ----------


@pytest.mark.parametrize(
    ("text", "type", "is_next", "is_submit"),
    [
        ("Next", "button", True, False),
        ("Save and continue", "button", True, False),
        ("Continue", "submit", True, False),
        ("Back", "button", False, False),
        ("Submit", "submit", False, True),
        ("Submit Application", "submit", False, True),
        ("Send application", "submit", False, True),
        ("Apply now", "button", False, True),
        ("Continue to submit", "button", False, True),
        ("Go", "submit", False, True),  # an unlabeled submit is treated as submit
    ],
)
def test_next_and_submit_buttons(text: str, type: str, is_next: bool, is_submit: bool) -> None:
    b = Button(text, type, True, "#b")
    assert GENERIC.is_next(b) is is_next
    assert GENERIC.is_final_submit(b) is is_submit


def test_adapter_pick() -> None:
    assert pick(_page(fields=[_f("x", name="job_application[first_name]")])) is GREENHOUSE
    assert pick(_page(fields=[_f("x", name="urls[LinkedIn]")])) is LEVER
    assert pick(_page(fields=[_f("x", name="fullName")])) is GENERIC


def test_host_fence() -> None:
    allowed = ["mock-sites", "127.0.0.1"]
    assert host_allowed("http://mock-sites:8090/boards/x.html", allowed)
    assert host_allowed("http://127.0.0.1:5000/x", allowed)
    assert host_allowed("data:text/plain,hi", allowed)
    assert not host_allowed("https://boards.greenhouse.io/acme", allowed)
    assert not host_allowed("https://mock-sites.evil.com/x", allowed)
    assert not host_allowed("file:///etc/passwd", allowed)
    assert not host_allowed("javascript:alert(1)", allowed)
