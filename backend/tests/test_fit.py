"""STRATEGY section 4 points (services/fit.py)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.profile import Candidate, Filters, Skills
from app.services import fit

NOW = datetime(2026, 12, 26, tzinfo=UTC)
CANDIDATE = Candidate(
    skills=Skills(
        strong=["Python", "Django REST Framework", "FastAPI", "PostgreSQL", "REST APIs",
                "JWT / OAuth2 / Azure AD", "Celery"],
        good=["Database migrations", "RAG", "LLM APIs (Groq, Gemini, Ollama)"],
        basic=["React", "JavaScript"],
    )
)  # fmt: skip


def test_only_profile_skills_match_and_aliases_count():
    m = fit.match_skills(
        ["Python 3", "Postgres", "DRF", "RESTful APIs", "OAuth", "Alembic", "Kafka", "AWS"],
        CANDIDATE,
    )
    assert m.matched == [
        "Python", "PostgreSQL", "Django REST Framework", "REST APIs",
        "JWT / OAuth2 / Azure AD", "Database migrations",
    ]  # fmt: skip
    assert m.missing == ["Kafka", "AWS"]
    assert m.share == 6 / 8


def test_basic_skills_count_half_and_java_is_not_javascript():
    m = fit.match_skills(["React", "Java"], CANDIDATE)
    assert m.matched == ["React"] and m.missing == ["Java"]
    assert m.share == 0.5 / 2


def test_node_js_is_not_javascript():
    assert fit.match_skills(["Node.js"], CANDIDATE).matched == []


def test_no_skills_listed_is_half():
    assert fit.match_skills([], CANDIDATE).share == fit.UNKNOWN_SHARE


def test_repeats_count_once():
    m = fit.match_skills(["Python", "python", "Kafka"], CANDIDATE)
    assert m.share == 1 / 2


@pytest.mark.parametrize(
    ("low", "high", "points"),
    [
        (None, None, 10),
        (2, 4, 15), (1, 3, 15), (0, None, 15), (2, None, 15),
        (1, 2, 10),  # range ends below 2.5 years
        (3, 5, 8),
        (4, 6, 0),
    ],
)  # fmt: skip
def test_experience_points(low, high, points):
    assert fit.experience_points(low, high, 2.5) == points


@pytest.mark.parametrize(
    ("title", "points"),
    [
        ("Python Backend Developer", 10),
        ("Django Developer", 10),
        ("FastAPI Engineer", 10),
        ("Python Automation", 7),
        ("Backend Engineer", 6),
        ("API Platform Specialist", 6),
        ("GenAI Specialist", 5),
        ("Full Stack Lead", 5),
        ("Software Engineer", 3),
        ("Data Scientist", 0),
        # Priority order: developer 10, Forward Deployed Engineer 7, AI/GenAI 5.
        ("Forward Deployed Engineer", 7),
        ("Forward Deployed Software Engineer", 7),
        ("FDE - Enterprise Integrations", 7),
        ("Forward Deployed Engineer (Python)", 10),
    ],
)
def test_title_points(title, points):
    assert fit.title_points(title) == points


@pytest.mark.parametrize(
    ("location", "description", "points", "clash"),
    [
        ("Pune", "Python APIs.", 10, False),
        ("Pune", "Immediate joiners preferred.", 7, True),
        ("Pune", "Candidates who can join within 15 days.", 7, True),
        ("Pune", "Notice period: 15 days or less", 7, True),
        ("Pune", "Notice period up to 60 days is fine.", 10, False),
        ("Maharashtra", "Python APIs.", 7, False),  # vague: 5 * 0.7 -> 4, + 3
        ("India", "Python APIs.", 3, False),
        ("Chennai", "Python APIs.", 3, False),
    ],
)
def test_location_and_notice(location, description, points, clash):
    filters = Filters(locations=["Pune"])
    got = fit.location_notice_points(location, "Python Developer", description, filters, 30)
    assert got == (points, clash)


def test_short_notice_is_fine_when_the_candidate_can_join_soon():
    assert not fit.notice_clash("Immediate joiners only", 15)
    assert not fit.notice_clash("Immediate joiners only", None)


@pytest.mark.parametrize(("days", "points"), [(0, 5), (3, 5), (4, 3), (7, 3), (8, 0), (None, 2)])
def test_freshness(days, points):
    posted = None if days is None else NOW - timedelta(days=days, hours=1)
    assert fit.freshness_points(posted, NOW) == points


@pytest.mark.parametrize(
    ("text", "bonus"),
    [
        ("Build APIs for our CMMS and work order platform", 5),
        ("Enterprise SaaS workflow engine", 5),
        ("ERP integrations", 5),
        ("Consumer social app", 0),
        ("We hire for teams", 0),
    ],
)
def test_domain_bonus(text, bonus):
    assert fit.domain_bonus("Backend Engineer", text) == bonus


def test_flask_only_and_risks():
    assert fit.flask_only(["Python", "Flask"])
    assert not fit.flask_only(["Python", "Flask", "Django"])
    assert fit.screening_risks(3, True, True) == ["asks 3+ years", "immediate joiner", "Flask only"]
    assert fit.merge_risks(["asks 3+ years"], ["Asks 3+ years", "AWS required"]) == [
        "asks 3+ years", "AWS required",
    ]  # fmt: skip


def test_short_lists_are_padded_with_half_slots():
    assert fit.match_skills(["Python"], CANDIDATE, fit.MIN_SLOTS).share == (1 + 0.5 + 0.5) / 3
    assert fit.match_skills(["Kafka"], CANDIDATE, fit.MIN_SLOTS).share == (0 + 0.5 + 0.5) / 3
    assert fit.match_skills([], CANDIDATE, fit.MIN_SLOTS).share == 0.5
    four = ["Python", "Django REST Framework", "FastAPI", "Kafka"]
    assert fit.match_skills(four, CANDIDATE, fit.MIN_SLOTS).share == 3 / 4


def test_vague_skills_do_not_count_and_genai_is_llm_apis():
    m = fit.match_skills(["AI", "AI/ML", "Generative AI", "Python"], CANDIDATE)
    assert m.matched == ["LLM APIs (Groq, Gemini, Ollama)", "Python"]
    assert m.missing == [] and m.share == 1.0


def test_backend_is_not_a_skill():
    m = fit.match_skills(["Python", "Backend", "Backend Development"], CANDIDATE)
    assert m.missing == [] and m.share == 1.0


@pytest.mark.parametrize(
    ("risk", "kept"),
    [
        ("4-8 years experience required", False),
        ("Experience 3-6 years", False),
        ("asks 4+ years", False),
        ("Experience below required", False),
        ("Experience required", False),
        ("AWS required", True),
        ("Experience in HMIS required", True),
        ("Flask only", True),
    ],
)
def test_ai_years_risks_are_dropped(risk, kept):
    assert (fit.ai_risks([risk]) == [risk]) is kept


@pytest.mark.parametrize(
    ("title", "risk"),
    [
        ("Python Full Stack Developer II Trading Knowledge must", "Trading knowledge required"),
        ("Python Developer - Must have Kafka", "Kafka required"),
        ("AWS mandatory Backend Engineer", "AWS required"),
        ("Backend Developer (Django required)", "Django required"),
        ("Python Developer", None),
        ("Senior Backend Developer", None),
    ],
)
def test_title_must(title, risk):
    assert fit.title_must(title) == risk
