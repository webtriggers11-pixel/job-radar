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
    description_level: str | None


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


def salary_range_lpa(salary_text: str | None) -> tuple[float, float] | None:
    """Stated yearly (lowest, highest) in lakh rupees, or None when unknown, estimated
    or not INR."""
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
    if MONTHLY.search(salary_text):
        values = [v * 12 for v in values]
    low, high = min(values), max(values)
    if not (0.5 <= high <= 500):
        return None
    return round(low, 2), round(high, 2)


def max_salary_lpa(salary_text: str | None) -> float | None:
    found = salary_range_lpa(salary_text)
    return found[1] if found else None


def min_salary_lpa(salary_text: str | None) -> float | None:
    found = salary_range_lpa(salary_text)
    return found[0] if found else None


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


# ---------------------------------------------------- strategy rules (STRATEGY 3, 10)

PYTHON = "python"
# Other main languages: shown name -> phrases (normalised, whole words).
OTHER_LANGUAGES: dict[str, tuple[str, ...]] = {
    "Java": ("java", "spring boot", "spring", "j2ee", "hibernate"),
    ".NET": ("net", "c#", "asp net", "dotnet", "net core"),
    "PHP": ("php", "laravel", "codeigniter", "symfony"),
    "Node.js": ("node js", "nodejs", "node", "express js", "expressjs", "nestjs"),
    "Go": ("golang", "go lang"),
}
# A full description that names another language this many times more than Python
# (and at least MIN_OTHER_MENTIONS times) is a role in that language.
MAIN_LANGUAGE_RATIO = 3
MIN_OTHER_MENTIONS = 3


def _count(text: str, phrases: Iterable[str]) -> int:
    """Whole-word mentions in normalised text; longer phrases are counted first."""
    total = 0
    for phrase in sorted(phrases, key=len, reverse=True):
        pattern = rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])"
        total += len(re.findall(pattern, text))
        text = re.sub(pattern, " ", text)
    return total


def _lang_text(text: str | None) -> str:
    """Normalise but keep '#', so C# survives; 'JavaScript' stays one word."""
    return " ".join(re.sub(r"[^a-z0-9#]+", " ", (text or "").lower()).split())


def primary_language_reason(
    title: str, description: str | None, description_level: str | None
) -> str | None:
    """'wrong primary language: Java' when the role is mainly in another language.

    The title decides first ("Golang Developer"). A description only counts when it is
    full: a summary can leave Python out. Missing information passes.
    """
    title_text = _lang_text(title)
    if _count(title_text, (PYTHON,)) == 0:
        for name, phrases in OTHER_LANGUAGES.items():
            if name in ("Java", ".NET", "PHP"):
                continue  # these title words are already in excluded_title_words
            if _count(title_text, phrases):
                return f"wrong primary language: {name}"
    if description_level != "full" or not description:
        return None
    text = _lang_text(f"{title} {description}")
    python = _count(text, (PYTHON, "django", "fastapi", "flask"))
    counts = {name: _count(text, phrases) for name, phrases in OTHER_LANGUAGES.items()}
    name, other = max(counts.items(), key=lambda item: item[1])
    if other == 0:
        return None
    if python == 0 or (other >= MIN_OTHER_MENTIONS and other >= MAIN_LANGUAGE_RATIO * python):
        return f"wrong primary language: {name}"
    return None


# Product configuration roles: the work is in the product, not in Python.
PRODUCT_WORDS: dict[str, tuple[str, ...]] = {
    "Maximo": ("maximo",),
    "SAP": ("sap", "abap", "s 4hana", "s4hana"),
    "Salesforce": ("salesforce", "apex", "sfdc"),
    "ServiceNow": ("servicenow", "service now"),
    "HxGN/Infor EAM": ("hxgn", "infor eam", "infor"),
    "IFS": ("ifs",),
}
PRODUCT_MENTIONS = 3  # a description naming the product this often, without Python


def product_specialist_reason(title: str, description: str | None) -> str | None:
    title_text = normalise(title)
    for name, words in PRODUCT_WORDS.items():
        if _count(title_text, words):
            return f"product specialist: {name}"
    text = normalise(description)
    if not text or _count(text, (PYTHON,)):
        return None
    for name, words in PRODUCT_WORDS.items():
        if _count(text, words) >= PRODUCT_MENTIONS:
            return f"product specialist: {name}"
    return None


SENIOR_WORDS = ("senior", "sr", "lead", "principal", "staff", "architect", "manager")
# Titles where the word does not mean the level.
NOT_SENIOR = ("member of technical staff", "lead generation")
MAX_SENIOR_START = 3  # a senior title passes when the stated range starts at 3 or less


def senior_title_reason(title: str, min_exp: int | None) -> str | None:
    text = _without(normalise(title), NOT_SENIOR)
    for word in SENIOR_WORDS:
        if _has(text, word):
            if min_exp is not None and min_exp <= MAX_SENIOR_START:
                return None
            return f"senior title: {word}"
    return None


SCAM = "scam"
FEE = re.compile(
    r"\b(?:registration|joining|training|processing|security|placement|certification)"
    r"\s+(?:fee|fees|charges?|deposit)\b"
    r"|\b(?:refundable|security)\s+deposit\b"
    r"|\bpay\s+(?:a|the|an)?\s*(?:fee|deposit)\b"
    r"|\bpaid\s+(?:certificate|certification|training)\b",
    re.I,
)
# "We never charge any registration fee" is a warning against scams, not a scam.
NEGATED = re.compile(r"\b(?:no|never|not|nor|don'?t|doesn'?t|won'?t|without|free of)\b", re.I)
PERSONAL_EMAIL = re.compile(
    r"[\w.+-]+@(?:gmail|yahoo|hotmail|outlook|rediffmail|ymail)\.[a-z.]+", re.I
)
CHAT_NUMBER = re.compile(r"\b(?:whats\s?app|telegram)\b[^\n]{0,40}?\+?\d[\d\s-]{8,}", re.I)
WEBSITE = re.compile(r"https?://|\bwww\.", re.I)
SCAM_PHRASES = (
    "data entry from home", "data entry work from home", "typing job", "typing work",
    "earn per task", "copy paste work", "earn from home", "earn daily",
    "work from home and earn", "part time job from home",
)  # fmt: skip
NO_COMPANY = ("", "confidential", "not disclosed", "undisclosed", "na", "n a", "company")
MAX_SENSIBLE_LPA = 30  # for about 2 years of experience


HIGH_PAY_NOTE = "Pay seems high for 2 years - check seniority"


def pay_too_high(salary_text: str | None) -> bool:
    """Even the lowest stated figure is above 30 LPA."""
    low = min_salary_lpa(salary_text)
    return low is not None and low > MAX_SENSIBLE_LPA


def scam_signals(company: str, description: str | None) -> list[str]:
    """Every section 10 sign except pay. The Hirist placeholder "Unknown company" is
    not one: the alert email simply leaves the company out."""
    signals = []
    if normalise_company(company) in NO_COMPANY:
        signals.append("no company named")
    text = description or ""
    fees = FEE.finditer(text)
    if any(not NEGATED.search(text[max(0, m.start() - 50) : m.start()]) for m in fees):
        signals.append("asks for a fee or deposit")
    if (PERSONAL_EMAIL.search(text) or CHAT_NUMBER.search(text)) and not WEBSITE.search(text):
        signals.append("personal email or chat number only")
    plain = normalise(text)
    signals.extend(p for p in SCAM_PHRASES if _has(plain, normalise(p)))
    return signals


def scam_reason(company: str, description: str | None, salary_text: str | None) -> str | None:
    """'scam: <signs>' when any sign is present. Very high pay only adds to other signs;
    alone it is a note for the user (high_pay_note), not a rejection."""
    signals = scam_signals(company, description)
    if not signals:
        return None
    if pay_too_high(salary_text):
        signals.append(f"pay above {MAX_SENSIBLE_LPA} LPA")
    return f"{SCAM}: {', '.join(signals)}"


def high_pay_note(company: str, description: str | None, salary_text: str | None) -> str | None:
    if pay_too_high(salary_text) and not scam_signals(company, description):
        return HIGH_PAY_NOTE
    return None


# --------------------------------------------------------------- all rules


def check(job: JobFacts, filters: Filters, candidate: Candidate, now: datetime) -> str | None:
    """First reason the job fails, or None if it passes every rule."""
    if job.posted_at is not None and job.posted_at < now - timedelta(days=filters.max_age_days):
        return f"older than {filters.max_age_days} days"
    if job.min_exp is not None and job.min_exp > filters.max_min_experience:
        return f"needs {job.min_exp}+ years"
    if company_blocked(job.company, filters.blocked_companies):
        return "blocked company"
    reason = (
        scam_reason(job.company, job.description, job.salary_text)
        or product_specialist_reason(job.title, job.description)
        or primary_language_reason(job.title, job.description, job.description_level)
        or senior_title_reason(job.title, job.min_exp)
        or title_reason(job.title, filters)
        or location_reason(job.location, job.title, filters)
    )
    if reason:
        return reason
    top = max_salary_lpa(job.salary_text)
    if top is not None and candidate.min_ctc_lpa is not None and top < candidate.min_ctc_lpa:
        return "salary below minimum"
    return None
