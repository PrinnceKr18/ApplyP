import pytest

from app.schemas.resume import UnverifiedValue
from app.services.grounding import SourceText
from app.services.resume_mapping import extraction_to_profile, unaccepted, unverified_values
from app.services.resume_text import (
    ResumeFormat,
    UnsupportedFileError,
    extract_text,
    sniff_format,
)
from tests.resume_fixtures import (
    INVENTED_BULLET,
    RESUME_TEXT,
    docx_bytes,
    extraction,
    pdf_bytes,
)

# ---------- grounding ----------

SOURCE = SourceText(RESUME_TEXT)


@pytest.mark.parametrize(
    "value",
    [
        "Riya Sharma",
        "RIYA   sharma",  # case and spacing
        "Reduced average answer latency by 30% with response caching",
        "B.Tech",
        "2022 – 2026",  # en dash vs hyphen
        "LangChain",
        "Built a RAG chatbot over 2,000 support documents",
    ],
)
def test_values_in_the_resume_are_grounded(value: str) -> None:
    assert SOURCE.grounds(value)[0]


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("Reduced average answer latency by 40% with response caching", "40"),
        ("Graduated in 2027", "2027"),
        ("Led a team of engineers at Google building search ranking", "words"),
        ("Kubernetes", "words"),
    ],
)
def test_invented_values_are_flagged(value: str, why: str) -> None:
    ok, reason = SOURCE.grounds(value)
    assert not ok
    assert why in reason


# ---------- file handling ----------


def test_formats_are_detected_from_content() -> None:
    assert sniff_format(pdf_bytes()) is ResumeFormat.PDF
    assert sniff_format(docx_bytes()) is ResumeFormat.DOCX


@pytest.mark.parametrize(
    "data", [b"plain text resume", b"MZ\x90\x00executable", b"PK\x03\x04not a real zip"]
)
def test_other_files_are_rejected(data: bytes) -> None:
    with pytest.raises(UnsupportedFileError):
        sniff_format(data)


@pytest.mark.parametrize("make", [pdf_bytes, docx_bytes])
def test_text_is_extracted_from_pdf_and_docx(make: object) -> None:
    _, text = extract_text(make())  # type: ignore[operator]
    assert "Riya Sharma" in text
    assert "Reduced average answer latency by 30%" in text


def test_image_only_or_empty_files_are_explained() -> None:
    with pytest.raises(UnsupportedFileError, match="Scanned"):
        extract_text(docx_bytes(["Riya"]))


# ---------- mapping and verification ----------


def test_extraction_maps_to_profile_and_flags_only_the_invention() -> None:
    profile, notes = extraction_to_profile(extraction())
    assert notes == []
    assert profile.education[0].cgpa == 8.6
    assert profile.skills.genai_agentic_ai == ["LangChain"]
    assert profile.preferences.application_policy == "review_required"

    issues = unverified_values(profile, RESUME_TEXT)
    assert [(i.path, i.value) for i in issues] == [
        ("experience[0].description[2]", INVENTED_BULLET)
    ]


def test_clean_extraction_has_nothing_unverified() -> None:
    profile, _ = extraction_to_profile(extraction(with_invention=False))
    assert unverified_values(profile, RESUME_TEXT) == []


def test_non_ten_point_grades_are_not_imported_as_cgpa() -> None:
    x = extraction(with_invention=False)
    x.education[0].grade, x.education[0].grade_scale = 86.0, 100
    profile, notes = extraction_to_profile(x)
    assert profile.education[0].cgpa is None
    assert "not on a 10-point scale" in notes[0]


def test_only_exactly_accepted_values_are_waived() -> None:
    issue = UnverifiedValue(path="a", value="x", reason="r")
    assert unaccepted([issue], [UnverifiedValue(path="a", value="x")]) == []
    assert unaccepted([issue], [UnverifiedValue(path="a", value="y")]) == [issue]
