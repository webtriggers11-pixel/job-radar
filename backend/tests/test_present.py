"""Card verdict, apply route and score parts (services/present.py, UI.md 5)."""

import pytest

from app.models import Score
from app.services import present


def score(total, estimate=None, risks=(), technical=50):
    return Score(total=total, estimate=estimate, technical=technical, screening=30,
                 skills=0, experience=0, role=0, location=0, matched_skills=[], missing_skills=[],
                 details={"risks": list(risks),
                          "mandatory": {"matched": ["Python"], "missing": ["AWS"]},
                          "preferred": {"matched": [], "missing": ["Kafka"]},
                          "parts": {"mandatory": 23}})  # fmt: skip


@pytest.mark.parametrize(
    ("level", "s", "verdict"),
    [
        ("full", score(85), "strong"),
        ("full", score(85, risks=["AWS required"]), "check"),
        ("full", score(72), "check"),
        ("partial", score(75, estimate=88), "check"),
        ("partial", score(60, estimate=60), "weak"),
        ("full", score(50), "weak"),
        ("full", None, "weak"),
    ],
)
def test_verdict(level, s, verdict):
    assert present.verdict(level, s) == verdict


@pytest.mark.parametrize(
    ("apply_type", "sources", "route"),
    [
        ("job_board", ["linkedin"], "Quick apply on LinkedIn"),
        ("job_board", ["adzuna", "naukri"], "Quick apply on Naukri"),
        ("job_board", ["indeed"], "Apply on Indeed"),
        ("job_board", ["hirist"], "Apply on Hirist"),
        ("company_site", ["greenhouse"], "Company site"),
        ("email", ["indeed"], "Email"),
        ("job_board", [], "Job site"),
    ],
)
def test_apply_route(apply_type, sources, route):
    assert present.apply_route(apply_type, sources) == route


def test_card_score_new_and_old():
    new = present.card_score(score(75, estimate=88, risks=["AWS required"]))
    assert new["must_have"] == {"matched": ["Python"], "missing": ["AWS"]}
    assert new["nice_to_have"] == {"matched": [], "missing": ["Kafka"]}
    assert new["risks"] == ["AWS required"] and new["estimate"] == 88
    old = Score(total=70, skills=40, experience=10, role=10, location=10,
                matched_skills=["Python"], missing_skills=["Kafka"], details={})  # fmt: skip
    card = present.card_score(old)
    assert card["technical"] is None
    assert card["must_have"] == {"matched": ["Python"], "missing": ["Kafka"]}
    assert present.card_score(None)["risks"] == []
