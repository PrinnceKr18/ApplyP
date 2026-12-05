from app.core.redaction import REDACTED, redact, redact_text


def test_emails_and_phones_are_masked_in_free_text() -> None:
    out = redact_text("Contact jane.doe@example.com or +91 98765 43210 today")
    assert "example.com" not in out
    assert "98765" not in out
    assert out.count(REDACTED) == 2


def test_bearer_tokens_and_api_keys_are_masked() -> None:
    out = redact_text("Authorization: Bearer abc.def.ghi key=sk-ant-api03-ABCDEFGHIJKLMNOPQRST")
    assert "abc.def.ghi" not in out
    assert "ABCDEFGHIJKLMNOPQRST" not in out


def test_sensitive_keys_are_hidden_at_any_depth() -> None:
    data = {
        "user": {"email": "a@b.co", "Phone": "123", "skills": ["Python"]},
        "items": [{"password": "hunter2"}, {"expected-ctc": "12 LPA"}],
    }
    out = redact(data)
    assert out["user"]["email"] == REDACTED
    assert out["user"]["Phone"] == REDACTED
    assert out["user"]["skills"] == ["Python"]
    assert out["items"][0]["password"] == REDACTED
    assert out["items"][1]["expected-ctc"] == REDACTED


def test_non_sensitive_values_pass_through() -> None:
    assert redact({"count": 3, "ok": True, "title": "AI Engineer"}) == {
        "count": 3,
        "ok": True,
        "title": "AI Engineer",
    }


def test_years_and_short_numbers_are_not_mistaken_for_phones() -> None:
    assert redact_text("Graduated 2026 with 8.7 CGPA, job id 4821") == (
        "Graduated 2026 with 8.7 CGPA, job id 4821"
    )
