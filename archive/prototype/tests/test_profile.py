import pytest
from pydantic import ValidationError
from job_agent.profile.schema import CandidateProfile, EducationEntry

def test_application_policy_requires_review():
    profile = CandidateProfile()
    assert profile.preferences.application_policy == "review_required"

def test_invalid_cgpa_is_rejected():
    with pytest.raises(ValidationError):
        EducationEntry(degree="B.Tech", cgpa=11.0)

def test_user_roles_can_be_loaded():
    profile = CandidateProfile.model_validate({"preferences": {"target_roles": ["AI Engineer"]}})
    assert profile.preferences.target_roles == ["AI Engineer"]
