import pytest

from app.discovery.connectors.adzuna import normalize as adzuna_normalize
from app.discovery.connectors.ashby import normalize as ashby_normalize
from app.discovery.connectors.greenhouse import normalize as gh_normalize
from app.discovery.connectors.lever import normalize as lever_normalize
from app.discovery.normalize import (
    canonical_url,
    employment_type_from_text,
    fingerprint,
    html_to_text,
    location_search_terms,
    normalize_company,
    normalize_title,
    parse_experience,
    remote_type_from_text,
    sanitize_html,
    split_locations,
)
from tests.discovery_fixtures import adzuna_job, ashby_job, gh_job, lever_job

# ---------- connectors ----------


def test_greenhouse_posting_is_normalized() -> None:
    j = gh_normalize(gh_job(101), "examplelabs", "Example Labs")
    assert j.connector == "greenhouse" and j.source_job_id == "101"
    assert j.source_url == "https://job-boards.greenhouse.io/examplelabs/jobs/101"  # no gh_src
    assert j.description_html == "<p>Build ML systems. 0-2 years of experience.</p>"
    assert j.description_text == "Build ML systems. 0-2 years of experience."
    assert (j.experience_min, j.experience_max) == (0, 2)
    assert j.remote_type == "unknown"  # Greenhouse doesn't say; ApplyP doesn't guess
    assert j.locations == ["Bengaluru, India"]
    assert j.posted_at is not None


def test_lever_posting_is_normalized() -> None:
    j = lever_normalize(lever_job(), "examplepay", "ExamplePay")
    assert j.employment_type == "internship" and j.remote_type == "hybrid"
    assert "Requirements" in j.description_text and "- Python" in j.description_text
    assert j.apply_url is not None and j.apply_url.endswith("/apply")
    assert j.posted_at is not None and j.posted_at.year == 2026


def test_ashby_posting_is_normalized_and_sanitized() -> None:
    j = ashby_normalize(ashby_job(), "exampleai", "Example AI")
    assert j.locations == ["Bengaluru", "Remote - India"]
    assert j.remote_type == "onsite" and j.employment_type == "full_time"
    assert j.description_html is not None and "script" not in j.description_html


def test_adzuna_posting_is_normalized() -> None:
    j = adzuna_normalize(adzuna_job())
    assert j.title == "Data Analyst" and j.company_name == "Example Analytics Pvt Ltd"
    assert j.employment_type == "full_time" and j.description_html is None
    assert (j.experience_min, j.experience_max) == (1, 3)


@pytest.mark.parametrize(
    "bad", [{"title": ""}, {"absolute_url": "http://insecure.example/job"}, {"absolute_url": None}]
)
def test_postings_without_title_or_https_url_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        gh_normalize({**gh_job(1), **bad}, "examplelabs", None)


# ---------- HTML ----------


def test_sanitizer_keeps_formatting_and_drops_active_content() -> None:
    raw = (
        '<p onclick="x()">Hi <b>there</b></p><script>steal()</script>'
        '<a href="javascript:alert(1)">bad</a><a href="https://ok.example">ok</a>'
        '<img src=x onerror=alert(1)><iframe src="https://evil.example"></iframe>'
    )
    out = sanitize_html(raw) or ""
    assert "<b>there</b>" in out and "onclick" not in out and "script" not in out
    assert "javascript:" not in out and "<img" not in out and "<iframe" not in out
    assert 'href="https://ok.example"' in out and "noopener" in out


def test_html_to_text_keeps_lines_and_bullets() -> None:
    assert html_to_text("<p>A</p><ul><li>one</li><li>two &amp; three</li></ul>") == (
        "A\n\n- one\n\n- two & three"
    )


# ---------- heuristics ----------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("We need 2-4 years of experience", (2, 4)),
        ("3+ years in backend", (3, None)),
        ("minimum of 5 yrs", (5, None)),
        ("at least 1 year", (1, None)),
        ("2 years of relevant experience", (2, None)),
        ("Founded 25 years ago, we have 100 years combined", (None, None)),
        ("no experience needed", (None, None)),
    ],
)
def test_experience_is_read_only_when_stated(text: str, expected: tuple[int, int]) -> None:
    assert parse_experience(text) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Remote - India", "remote"),
        ("Bengaluru (Hybrid)", "hybrid"),
        ("Work from home", "remote"),
        ("Pune", "unknown"),
    ],
)
def test_remote_type_from_location_text(value: str, expected: str) -> None:
    assert remote_type_from_text(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Full-time", "full_time"),
        ("Intern", "internship"),
        ("Summer Internship", "internship"),
        ("part time", "part_time"),
        ("Contract", "contract"),
        ("", "unknown"),
    ],
)
def test_employment_type_mapping(value: str, expected: str) -> None:
    assert employment_type_from_text(value) == expected


# ---------- dedup keys ----------


def test_fingerprint_ignores_cosmetic_differences() -> None:
    a = fingerprint("Example Labs Pvt. Ltd.", "Sr. ML Engineer", ["Bangalore, India"])
    b = fingerprint("example labs", "Senior ML Engineer", ["Bengaluru India"])
    assert a == b
    assert a != fingerprint("Example Labs", "Senior ML Engineer", ["Pune"])
    assert a != fingerprint("Example Labs", "ML Engineer", ["Bengaluru"])


def test_normalizers() -> None:
    assert normalize_company("Acme Technologies Private Limited") == "acme technologies"
    assert normalize_title("Sr. Software Engg - II") == "senior software engineer 2"
    assert split_locations("Bengaluru; Pune | Remote / bengaluru") == [
        "Bengaluru",
        "Pune",
        "Remote",
    ]
    assert location_search_terms("Bangalore") == ["bangalore", "bengaluru"]
    assert {"india", "pune", "gurugram"} <= set(location_search_terms("India"))


def test_canonical_url_strips_tracking() -> None:
    assert (
        canonical_url("HTTPS://Jobs.Lever.co/acme/123/?utm_source=x&lever-source=y&team=ml#top")
        == "https://jobs.lever.co/acme/123?team=ml"
    )
