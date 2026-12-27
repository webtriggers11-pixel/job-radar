"""Points for STRATEGY section 4. Pure functions: no network or database.

Technical fit (60): mandatory skills 35, preferred skills 10, role and domain 15.
Screening pass (40): experience 15, title 10, location and notice 10, freshness 5.

The AI only lists the posting's skills and judges the role (0-10). Python decides
which skills the candidate has (only skills in the profile count) and every other point.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime

from app.profile import Candidate, Filters
from app.services import rules
from app.services.dedupe import normalise

MANDATORY_POINTS = 35
PREFERRED_POINTS = 10
ROLE_AI_POINTS = 10
DOMAIN_BONUS = 5
MAX_LISTED = 10

# Other ways a posting names a profile skill (keys are normalised profile skills or parts).
SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "postgresql": ("postgres", "psql", "postgre"),
    "django rest framework": ("drf", "django rest"),
    "rest apis": ("rest", "restful", "rest api", "restful apis", "api development", "apis"),
    "microservices": ("microservice", "micro services", "microservice architecture"),
    "llm apis": (
        "llm",
        "llms",
        "openai",
        "gpt",
        "large language models",
        "gemini",
        "groq",
        "generative ai",
        "genai",
        "gen ai",
        "llm integration",
    ),
    "jwt": ("json web token", "json web tokens"),
    "oauth2": ("oauth", "oauth 2", "oauth 2 0", "oidc", "openid connect"),
    "azure ad": ("entra", "entra id", "active directory", "azure active directory"),
    "rbac": ("role based access", "role based access control", "access control"),
    "rag": ("retrieval augmented generation", "retrieval augmented"),
    "pgvector": ("vector database", "vector databases", "vector db", "vector search"),
    "database migrations": ("alembic", "migrations", "django migrations", "schema migrations"),
    "django orm": ("orm",),
    "transactions and locking": ("transactions", "database transactions", "locking"),
    "ci cd": ("ci", "continuous integration", "cicd", "ci cd pipelines"),
    "cron": ("cron jobs", "cronjob", "cron job", "scheduled jobs"),
    "asyncio": ("async", "async await", "asynchronous programming", "async python"),
    "docker compose": ("docker-compose",),
    "git": ("github", "gitlab", "version control"),
    "pytest": ("unit testing", "unittest", "unit tests"),
    "redis": ("redis cache",),
    "celery": ("task queues", "task queue"),
    "next js": ("nextjs",),
    "linux": ("unix",),
    "webhooks": ("webhook",),
}

# A tier's weight in the skill share: strong and good are used at work or in a
# deployed project (STRATEGY 4: "really used"); basic counts half.
TIER_WEIGHT = {"strong": 1.0, "good": 1.0, "basic": 0.5}
# No skills listed (a short summary): half the points, not zero and not full.
UNKNOWN_SHARE = 0.5
# On a summary the AI often names only one or two skills. Below this many, each
# unknown slot counts half, so "Python" alone is not 35/35 and one miss is not 0.
MIN_SLOTS = 3
# Too vague to be a skill either way.
VAGUE_SKILLS = (
    "ai", "ml", "ai ml", "artificial intelligence", "technology", "coding", "programming",
    "backend", "back end", "backend development", "backend engineering",
    "server side", "software development", "software engineering",
)  # fmt: skip

DOMAIN_WORDS = (
    "erp", "eam", "cmms", "enterprise asset", "asset management", "maintenance management",
    "work order", "work orders", "workflow", "workflows", "enterprise saas", "b2b saas",
    "manufacturing", "plant maintenance", "field service",
)  # fmt: skip


def _keys(skill: str) -> set[str]:
    """'JWT / OAuth2 / Azure AD' -> its whole name, each part, and their aliases."""
    keys = {normalise(skill)}
    keys.update(normalise(part) for part in re.split(r"[/(),]", skill))
    for key in list(keys):
        keys.update(normalise(a) for a in SKILL_ALIASES.get(key, ()))
    return {k for k in keys if k}


def _same(job_key: str, profile_key: str) -> bool:
    """Equal, or one is a whole-word part of the other ('python 3' ~ 'python')."""
    a, b = f" {job_key} ", f" {profile_key} "
    return job_key == profile_key or a in b or b in a


@dataclass
class SkillMatch:
    matched: list[str] = field(default_factory=list)  # profile skill names
    missing: list[str] = field(default_factory=list)  # posting skill names
    share: float = UNKNOWN_SHARE


def match_skills(job_skills: list[str], candidate: Candidate, min_slots: int = 0) -> SkillMatch:
    """Which of the job's skills the candidate has. Only profile skills can match.

    With min_slots, a list shorter than that is padded with unknown skills worth half.
    """
    tiers = [
        (name, tier, _keys(name))
        for tier in ("strong", "good", "basic")
        for name in getattr(candidate.skills, tier)
    ]
    result, seen, weight, count = SkillMatch(), set(), 0.0, 0
    for raw in job_skills[: MAX_LISTED * 2]:
        name = " ".join(str(raw).split())[:60]
        key = normalise(name)
        if not key or key in seen or key in VAGUE_SKILLS:
            continue
        seen.add(key)
        count += 1
        hit = next(
            ((n, t) for n, t, keys in tiers if any(_same(key, k) for k in keys)),
            None,
        )
        if hit:
            weight += TIER_WEIGHT[hit[1]]
            if hit[0] not in result.matched:
                result.matched.append(hit[0])
        else:
            result.missing.append(name)
    if count < min_slots:
        weight += UNKNOWN_SHARE * (min_slots - count)
        count = min_slots
    if count:
        result.share = weight / count
    result.matched, result.missing = result.matched[:MAX_LISTED], result.missing[:MAX_LISTED]
    return result


def domain_bonus(title: str, description: str | None) -> int:
    text = normalise(f"{title} {description or ''}")
    return DOMAIN_BONUS if any(rules._has(text, normalise(w)) for w in DOMAIN_WORDS) else 0


# ------------------------------------------------------------------ screening


def experience_points(min_exp: int | None, max_exp: int | None, years: float | None) -> int:
    """15 when the candidate's years are inside the range; 8 when it starts at 3;
    0 at 4 or more. Unknown range: 10. Range ending below the candidate: 10."""
    if min_exp is None:
        return 10
    if years is None:
        return 10
    if min_exp >= 4:
        return 0
    if min_exp >= 3 and years < 3:
        return 8
    if min_exp <= years and (max_exp is None or years <= max_exp):
        return 15
    if max_exp is not None and max_exp < years:
        return 10
    return 8


LANGUAGE_WORDS = ("python", "django", "fastapi", "drf", "django rest framework")
BACKEND_WORDS = ("backend", "back end", "api", "apis", "server side")
ROLE_WORDS = ("developer", "engineer", "programmer", "sde")
NEAR_WORDS = ("full stack", "fullstack", "ai engineer", "genai", "llm", "gen ai")
# Priority 2 (STRATEGY section 1): client integration and deployment work.
FDE_WORDS = ("forward deployed", "forward-deployed", "fde")
FDE_POINTS = 7
GENERIC_WORDS = (
    "software engineer", "software developer", "sde", "member of technical staff",
    "product engineer", "application developer", "platform engineer",
)  # fmt: skip


def title_points(title: str) -> int:
    """10 when the title is close to the resume headline (Python Backend / Django /
    FastAPI Developer); 7 for Forward Deployed Engineer; less for backend-only, AI or
    full stack, or generic titles."""
    text = normalise(title)
    has = lambda words: any(rules._has(text, w) for w in words)  # noqa: E731
    if has(LANGUAGE_WORDS):
        return 10 if has(BACKEND_WORDS) or has(ROLE_WORDS) else 7
    if has(FDE_WORDS):
        return FDE_POINTS
    if has(BACKEND_WORDS):
        return 6
    if has(NEAR_WORDS):
        return 5
    if has(GENERIC_WORDS):
        return 3
    return 0


SHORT_NOTICE = re.compile(
    r"\bimmediate(?:ly)?\s+(?:joiners?|joining|start|available)\b"
    r"|\bjoin\s+(?:immediately|within\s+(?:\d{1,2}|a\s+week|one\s+week|two\s+weeks)\b)"
    r"|\bnotice\s+period\s*(?:of|:|-)?\s*(?:0|15|less\s+than\s+(?:15|30)|max(?:imum)?\s+15)\b"
    r"|\b(?:0|15)\s*days?\s+notice\b",
    re.I,
)
SHORT_NOTICE_DAYS = 15
NOTICE_POINTS = 3


def notice_clash(text: str | None, notice_days: int | None) -> bool:
    """The posting wants someone who can join sooner than the candidate's notice."""
    if not text or notice_days is None or notice_days <= SHORT_NOTICE_DAYS:
        return False
    return SHORT_NOTICE.search(text) is not None


def location_notice_points(
    location: str | None, title: str, description: str | None, filters: Filters, notice: int | None
) -> tuple[int, bool]:
    """Location 7 (from the 0/5/10 location points) + notice 3. Returns (points, clash)."""
    place = round(rules.location_points(location, title, filters) * 0.7)
    clash = notice_clash(description, notice)
    return place + (0 if clash else NOTICE_POINTS), clash


def freshness_points(posted_at: datetime | None, now: datetime) -> int:
    """0-3 days: 5; 4-7 days: 3; older: 0. No date (LinkedIn alerts): 2."""
    if posted_at is None:
        return 2
    days = (now - posted_at).days
    if days <= 3:
        return 5
    if days <= 7:
        return 3
    return 0


# ---------------------------------------------------------------------- risks


# "... Trading Knowledge must", "AWS mandatory", "Must have Kafka" in a title (review
# 26 Dec #19): a risk, and TITLE_MUST_POINTS off the screening score.
MUST_WORDS = {"must", "mandatory", "required"}
KNOWLEDGE_WORDS = {"knowledge", "experience", "exp", "skills", "skill", "background"}
MUST_HAVE = re.compile(r"\bmust[\s-]+have\s+([A-Za-z0-9.+#/ ]{2,30}?)\s*(?:$|[,;:()|\-])", re.I)
TITLE_MUST_POINTS = 10


def title_must(title: str) -> str | None:
    """'<words> required' when the title says must, required or mandatory, else None."""
    text = " ".join(title.split())
    found = MUST_HAVE.search(text)
    if found:
        return f"{found.group(1).strip()} required"
    words = [w.strip(".,;:()|-") for w in text.split()]
    for i, word in enumerate(words):
        if word.lower() not in MUST_WORDS:
            continue
        if i == 0:  # "Required: ..." / "Must ..." at the start: the words follow
            rest = " ".join(words[1:4]).strip()
            return f"{rest} required" if rest else "something required"
        phrase = words[i - 1]
        if phrase.lower() in KNOWLEDGE_WORDS and i >= 2:
            phrase = f"{words[i - 2]} {phrase.lower()}"
        return f"{phrase} required"
    return None


def screening_risks(min_exp: int | None, clash: bool, flask_only: bool) -> list[str]:
    risks = []
    if min_exp is not None and min_exp >= 3:
        risks.append(f"asks {min_exp}+ years")
    if clash:
        risks.append("immediate joiner")
    if flask_only:
        risks.append("Flask only")
    return risks


def flask_only(job_skills: list[str]) -> bool:
    keys = {normalise(s) for s in job_skills}
    return "flask" in keys and not keys & {"django", "fastapi", "django rest framework", "drf"}


# Python adds the years risk itself ("asks 3+ years"); the AI's copies only repeat it.
YEARS_RISK = re.compile(
    r"\b\d+\s*\+?\s*(?:-|to|–)?\s*\d*\s*(?:years?|yrs?)\b|\byears?\b|\bexperience\s+below\b"
    r"|^experience(?:\s+(?:required|needed|mismatch))?$",
    re.I,
)


def ai_risks(risks: list[str]) -> list[str]:
    return [r for r in risks if not YEARS_RISK.search(" ".join(str(r).split()))]


def merge_risks(first: list[str], second: list[str], limit: int = 5) -> list[str]:
    out: list[str] = []
    for risk in [*first, *second]:
        risk = " ".join(str(risk).split())[:80]
        if risk and risk.lower() not in {r.lower() for r in out}:
            out.append(risk)
    return out[:limit]
