import pytest
from pydantic import ValidationError

from app.profile import load_profile


def test_load_profile(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text(
        "sources:\n"
        "  greenhouse:\n    - {slug: acme, name: Acme}\n"
        "  lever:\n    - {slug: beta, region: eu}\n"
        "  adzuna:\n    searches:\n      - {what: python, where: Pune}\n",
        encoding="utf-8",
    )
    profile = load_profile(path)
    assert profile.sources.greenhouse[0].name == "Acme"
    assert profile.sources.lever[0].region == "eu"
    assert profile.sources.adzuna.max_days_old == 10
    assert profile.sources.ashby == []


def test_empty_profile_uses_defaults(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text("", encoding="utf-8")
    assert load_profile(path).sources.request_delay_seconds == 1.0


def test_missing_profile_is_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_profile(tmp_path / "nope.yaml")


def test_invalid_profile_is_rejected(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text("sources:\n  lever:\n    - {slug: x, region: mars}\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_profile(path)


def test_candidate_filters_and_scoring(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text(
        "candidate:\n"
        "  experience_years: 2.5\n"
        "  min_ctc_lpa: 6\n"
        "  skills:\n    strong: [Python]\n    basic: [React]\n"
        "filters:\n  blocked_companies: [Old Employer]\n"
        "scoring:\n  max_jobs_per_run: 5\n",
        encoding="utf-8",
    )
    profile = load_profile(path)
    assert profile.candidate.skills.all() == ["Python", "React"]
    assert profile.filters.max_age_days == 10
    assert profile.filters.max_min_experience == 4
    assert profile.filters.blocked_companies == ["Old Employer"]
    assert profile.scoring.max_jobs_per_run == 5
    assert profile.scoring.min_score == 65


def test_bad_scoring_value_is_rejected(tmp_path):
    path = tmp_path / "profile.yaml"
    path.write_text("scoring:\n  min_score: 150\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_profile(path)
