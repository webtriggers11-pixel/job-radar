"""What a job card shows: verdict, apply route and the score in plain parts (UI.md 5).

Pure functions, so the dashboard and Telegram use the same rules.
"""

from typing import Any

from app.models import Score

STRONG_SCORE = 80  # UI.md: Strong match = Full description and 80+
CHECK_SCORE = 65  # below this (score or estimate), a job is Weak

# Sources where the job is applied to on the job board itself.
QUICK_APPLY = {"linkedin": "LinkedIn", "naukri": "Naukri"}
BOARD_NAMES = {
    "indeed": "Indeed",
    "hirist": "Hirist",
    "adzuna": "the job site (via Adzuna)",
    "linkedin": "LinkedIn",
    "naukri": "Naukri",
}


def card_score(score: Score | None) -> dict[str, Any]:
    """Score parts for a card. Older scores (before score-v4) have no split or risks."""
    if score is None:
        return {
            "technical": None, "screening": None, "estimate": None, "parts": {},
            "must_have": {"matched": [], "missing": []},
            "nice_to_have": {"matched": [], "missing": []},
            "risks": [],
        }  # fmt: skip
    details = score.details or {}
    if score.technical is None:
        must = {"matched": score.matched_skills, "missing": score.missing_skills}
        nice: dict[str, list[str]] = {"matched": [], "missing": []}
    else:
        must = details.get("mandatory") or {"matched": [], "missing": []}
        nice = details.get("preferred") or {"matched": [], "missing": []}
    return {
        "technical": score.technical,
        "screening": score.screening,
        "estimate": score.estimate,
        "parts": details.get("parts", {}),
        "must_have": must,
        "nice_to_have": nice,
        "risks": details.get("risks", []),
    }


def verdict(description_level: str | None, score: Score | None) -> str:
    """'strong', 'check' or 'weak'.

    strong: Full description, 80+, no known risk.
    check:  80+ with a risk, an estimated (summary-only) score, or a Full 65-79.
            Only when the score or estimate reaches 65.
    weak:   everything else.
    """
    if score is None:
        return "weak"
    risks = (score.details or {}).get("risks", [])
    full = description_level == "full"
    if full and score.total >= STRONG_SCORE and not risks:
        return "strong"
    best = max(score.total, score.estimate or 0)
    return "check" if best >= CHECK_SCORE else "weak"


def apply_route(apply_type: str | None, sources: list[str]) -> str:
    """'Quick apply on LinkedIn', 'Company site', 'Email' or 'Apply on Indeed'."""
    if apply_type == "email":
        return "Email"
    if apply_type == "company_site":
        return "Company site"
    for source in sources:
        if source in QUICK_APPLY:
            return f"Quick apply on {QUICK_APPLY[source]}"
    for source in sources:
        if source in BOARD_NAMES:
            return f"Apply on {BOARD_NAMES[source]}"
    return "Job site"
