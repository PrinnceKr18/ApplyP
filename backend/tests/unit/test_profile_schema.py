"""Ported from the prototype's tests/test_profile.py."""

import pytest
from pydantic import ValidationError

from app.schemas.profile import CandidateProfile, EducationEntry, PersonalDetails


def test_application_policy_requires_review() -> None:
    assert CandidateProfile().preferences.application_policy == "review_required"


def test_application_policy_cannot_be_relaxed() -> None:
    with pytest.raises(ValidationError):
        CandidateProfile.model_validate({"preferences": {"application_policy": "auto_submit"}})


def test_invalid_cgpa_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EducationEntry(degree="B.Tech", cgpa=11.0)


def test_invalid_email_is_rejected() -> None:
    with pytest.raises(ValidationError):
        PersonalDetails(email="not-an-email")


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        CandidateProfile.model_validate({"invented_field": "x"})


def test_user_roles_can_be_loaded() -> None:
    profile = CandidateProfile.model_validate({"preferences": {"target_roles": ["AI Engineer"]}})
    assert profile.preferences.target_roles == ["AI Engineer"]
