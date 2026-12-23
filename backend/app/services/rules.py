"""Filter rules. Pure functions: no network or database. See TDD section 8.

Each rule returns None (pass) or a short reason. Missing information always passes.
"""

import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Protocol

from app.profile import Candidate, Filters
from app.services.dedupe import normalise, normalise_company


class JobFacts(Protocol):
    title: str
    company: str
    location: str | None
    description: str | None
    posted_at: datetime | None
    min_exp: int | None
    salary_text: str | None


# ---------------------------------------------------------------- locations

# Neighbourhoods and old names that alert sites use instead of the city.
CITY_ALIASES: dict[str, tuple[str, ...]] = {
    "mumbai": (
        "mumbai", "bombay", "andheri", "powai", "goregaon", "malad", "bandra", "bkc",
        "lower parel", "worli", "kurla", "vikhroli", "borivali", "kandivali", "dadar",
        "chembur", "ghatkopar", "mulund", "santacruz", "jogeshwari", "marol", "lalbaug",
    ),
    "navi mumbai": (
        "navi mumbai", "new mumbai", "vashi", "airoli", "belapur", "ghansoli", "kharghar",
        "nerul", "sanpada", "turbhe", "rabale", "mahape", "seawoods", "juinagar",
    ),
    "thane": ("thane", "wagle estate", "ghodbunder", "majiwada", "kolshet", "balkum"),
    "pune": (
        "pune", "poona", "hinjewadi", "hinjawadi", "kharadi", "magarpatta", "hadapsar",
        "baner", "viman nagar", "wakad", "aundh", "kalyani nagar", "pimpri", "chinchwad",
        "yerawada", "kothrud", "balewadi", "bavdhan", "shivajinagar",
    ),
    "bengaluru": (
        "bengaluru", "bangalore", "banglore", "whitefield", "electronic city", "koramangala",
        "hsr layout", "marathahalli", "bellandur", "indiranagar", "jp nagar", "hebbal",
        "manyata", "sarjapur", "yelahanka", "btm layout",
    ),
    "nashik": ("nashik", "nasik", "satpur", "ambad"),
}  # fmt: skip
CITY_ALIASES["bangalore"] = CITY_ALIASES["bengaluru"]
CITY_ALIASES["nasik"] = CITY_ALIASES["nashik"]

REMOTE_WORDS = ("remote", "home based", "work from home", "wfh", "anywhere", "distributed")
# A remote job mentioning one of these is open to someone in India.
INDIA_OK = (
    "india", "apac", "asia", "asia pacific", "worldwide", "global", "anywhere",
    "bangalore", "bengaluru", "delhi", "new delhi", "gurgaon", "gurugram", "noida",
    "hyderabad", "chennai", "kolkata", "ahmedabad", "jaipur", "kochi", "indore",
    "chandigarh", "coimbatore", "mumbai", "pune", "thane",
)  # fmt: skip
# Words that say nothing about the place. A location made only of these is unknown.
VAGUE_WORDS = (
    "india", "in", "ind", "maharashtra", "mh", "multiple", "locations", "location",
    "various", "hybrid", "onsite", "on site", "office", "flexible", "and", "or", "the",
    "based", "first", "friendly", "optional", "work", "from", "home", "remote",
)  # fmt: skip


def _has(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def _without(text: str, phrases: Iterable[str]) -> str:
    for phrase in sorted(phrases, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(phrase)}\b", " ", text)
    return " ".join(text.split())


def in_allowed_city(location: str | None, cities: Iterable[str]) -> bool:
    text = normalise(location)
    for city in cities:
        key = normalise(city)
        if any(_has(text, alias) for alias in CITY_ALIASES.get(key, (key,))):
            return True
    return False


def is_remote(location: str | None, title: str = "") -> bool:
    text = f"{normalise(location)} {normalise(title)}"
    return any(_has(text, word) for word in REMOTE_WORDS)


def remote_open_to_india(location: str | None) -> bool:
    """'Remote' or 'Home based - Worldwide' yes; 'Remote - Poland' or 'Home based - EMEA' no."""
    text = normalise(location)
    if any(_has(text, word) for word in INDIA_OK):
        return True
    return not _without(text, (*REMOTE_WORDS, *VAGUE_WORDS))


def is_vague_location(location: str | None) -> bool:
    return not _without(normalise(location), VAGUE_WORDS)


COUNTRY_ONLY = ("india", "in", "ind")


def is_country_only(location: str | None) -> bool:
    """'India' or 'IN': the country and nothing else. Unknown place, not remote."""
    return not _without(normalise(location), COUNTRY_ONLY)


def location_reason(location: str | None, title: str, filters: Filters) -> str | None:
    if not normalise(location) or in_allowed_city(location, filters.locations):
        return None
    if is_remote(location, title):
        if not filters.allow_remote_india:
            return "remote not wanted"
        return None if remote_open_to_india(location) else f"remote outside India: {location}"
    if is_vague_location(location):
        return None
    return f"location: {location}"


def location_points(location: str | None, title: str, filters: Filters) -> int:
    """Location part of the score (10). Done in Python so no location is sent to the AI.

    Allowed city, or remote open to India: 10. Just "India" (no remote word): 0, so it
    still passes but ranks below known places. Other vague text (e.g. "Maharashtra"): 5.
    """
    if in_allowed_city(location, filters.locations):
        return 10
    if is_remote(location, title) and remote_open_to_india(location):
        return 10
    if normalise(location) and is_country_only(location):
        return 0
    return 5 if is_vague_location(location) else 0


# --------------------------------------------------------------- experience

_YEARS = r"(?:years?|yrs?)"
_NUM = r"(\d{1,2}(?:\.\d)?)"
EXPERIENCE_PATTERNS = (
    re.compile(rf"\b{_NUM}\s*\+?\s*(?:-|–|to)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I),
    re.compile(rf"\b{_NUM}\s*\+\s*{_YEARS}", re.I),
    re.compile(rf"(?:at\s+least|minimum(?:\s+of)?|min\.?)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I),
    re.compile(rf"\b{_NUM}\s*{_YEARS}\s+(?:of\s+)?(?:[\w/.#+-]+\s+){{0,4}}experience", re.I),
    re.compile(rf"experience\s*(?:[:\-–]|of|required)?\s*{_NUM}\s*\+?\s*{_YEARS}", re.I),
)
EXPERIENCE_WORD = re.compile(r"\bexp(?:erience|erienced)?\b", re.I)
MAX_SENSIBLE_YEARS = 20


def parse_experience(title: str, description: str | None) -> tuple[int | None, int | None]:
    """Required years from the title and description: (min, max), or None when not stated.

    Only matches near the word 'experience' count in the description, so
    'founded 25 years ago' is ignored. The highest minimum wins:
    '5+ years overall, 2+ years Django' means 5.
    """
    found: list[tuple[int, int | None]] = []
    for text, need_context in ((title, False), (description or "", True)):
        taken: list[tuple[int, int]] = []  # '3-5 years' must not also count as '5 years'
        for pattern in EXPERIENCE_PATTERNS:
            for match in pattern.finditer(text):
                if any(match.start() < end and start < match.end() for start, end in taken):
                    continue
                if need_context:
                    window = text[max(0, match.start() - 60) : match.end() + 80]
                    if not EXPERIENCE_WORD.search(window):
                        continue
                low = int(float(match.group(1)))
                high = int(float(match.group(2))) if match.lastindex == 2 else None
                if low <= MAX_SENSIBLE_YEARS and (high is None or low <= high <= 30):
                    found.append((low, high))
                    taken.append(match.span())
    if not found:
        return None, None
    low, high = max(found, key=lambda item: item[0])
    return low, high


# ------------------------------------------------------------------- salary

_AMOUNT = re.compile(r"(\d+(?:,\d+)*(?:\.\d+)?)\s*(lpa|lakhs?|lacs?|l\b|cr\b|crores?|k\b)?", re.I)
FOREIGN_CURRENCY = re.compile(r"\$|€|£|\b(?:usd|eur|gbp|cad|aud|sgd)\b", re.I)
MONTHLY = re.compile(r"month|monthly|/\s*mo\b|\bpm\b|per\s+mon", re.I)
HOURLY_OR_DAILY = re.compile(r"hour|hourly|/\s*hr\b|\bday\b|daily", re.I)


def max_salary_lpa(salary_text: str | None) -> float | None:
    """Stated yearly maximum in lakh rupees, or None when unknown, estimated or not INR."""
    if not salary_text or "estimat" in salary_text.lower():
        return None
    if FOREIGN_CURRENCY.search(salary_text) or HOURLY_OR_DAILY.search(salary_text):
        return None
    values = []
    for number, unit in _AMOUNT.findall(salary_text):
        value = float(number.replace(",", ""))
        unit = unit.lower()
        if unit in ("lpa", "lakh", "lakhs", "lac", "lacs", "l"):
            lpa = value
        elif unit in ("cr", "crore", "crores"):
            lpa = value * 100
        elif unit == "k":
            lpa = value * 1000 / 100_000
        else:
            lpa = value / 100_000
        values.append(lpa)
    if not values:
        return None
    top = max(values)
    if MONTHLY.search(salary_text):
        top *= 12
    return round(top, 2) if 0.5 <= top <= 500 else None


# ------------------------------------------------------------------- titles


TITLE_KEYWORD = "title_keyword"


def title_reason(title: str, filters: Filters) -> str | None:
    """'title_keyword: has java' or 'title_keyword: no target word'. Exclude wins."""
    text = normalise(title)
    for word in filters.excluded_title_words:
        key = normalise(word)
        if key and _has(text, key):
            return f"{TITLE_KEYWORD}: has {word}"
    keys = [normalise(k) for k in filters.title_keywords]
    if any(keys) and not any(k and _has(text, k) for k in keys):
        return f"{TITLE_KEYWORD}: no target word"
    return None


def company_blocked(company: str, blocked: Iterable[str]) -> bool:
    name = normalise_company(company)
    for item in blocked:
        other = normalise_company(item)
        if other and (
            name == other or name.startswith(other + " ") or other.startswith(name + " ")
        ):
            return True
    return False


# --------------------------------------------------------------- all rules


def check(job: JobFacts, filters: Filters, candidate: Candidate, now: datetime) -> str | None:
    """First reason the job fails, or None if it passes every rule."""
    if job.posted_at is not None and job.posted_at < now - timedelta(days=filters.max_age_days):
        return f"older than {filters.max_age_days} days"
    if job.min_exp is not None and job.min_exp > filters.max_min_experience:
        return f"needs {job.min_exp}+ years"
    if company_blocked(job.company, filters.blocked_companies):
        return "blocked company"
    reason = title_reason(job.title, filters) or location_reason(job.location, job.title, filters)
    if reason:
        return reason
    top = max_salary_lpa(job.salary_text)
    if top is not None and candidate.min_ctc_lpa is not None and top < candidate.min_ctc_lpa:
        return "salary below minimum"
    return None
