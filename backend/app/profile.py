"""Loads backend/private/profile.yaml (git-ignored). Phase 1 keeps settings here."""

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

PROFILE_PATH = Path(__file__).resolve().parents[1] / "private" / "profile.yaml"


class BoardCompany(BaseModel):
    slug: str
    name: str | None = None
    region: Literal["global", "eu"] = "global"  # Lever only


class AdzunaSearch(BaseModel):
    what: str
    where: str | None = None


# STRATEGY section 2: these find product-configuration or senior roles, not Python
# backend work. Never used as Adzuna search words.
BLOCKED_SEARCH_TERMS = ("cmms", "eam", "maximo", "ifs", "sap")


def blocked_search_term(text: str) -> str | None:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return next((term for term in BLOCKED_SEARCH_TERMS if term in words), None)


class AdzunaConfig(BaseModel):
    max_days_old: int = Field(14, ge=1)
    results_per_page: int = Field(50, ge=1, le=50)
    max_pages: int = Field(1, ge=1, le=5)
    # Every keyword is searched in every location; no locations means all of India.
    keywords: list[str] = []
    locations: list[str] = []
    searches: list[AdzunaSearch] = []  # extra single searches
    # Adzuna shows the plan's limits only in the account, so stay well below them.
    max_requests: int = Field(50, ge=1)

    @model_validator(mode="after")
    def _no_blocked_terms(self) -> "AdzunaConfig":
        for what in [*self.keywords, *(s.what for s in self.searches)]:
            term = blocked_search_term(what)
            if term:
                raise ValueError(f"'{term}' must not be an Adzuna search word (STRATEGY 2)")
        return self

    def all_searches(self) -> list[AdzunaSearch]:
        """Keywords x locations, then the extra searches, without repeats."""
        wheres: list[str | None] = list(self.locations) or [None]
        found = [AdzunaSearch(what=k, where=w) for k in self.keywords for w in wheres]
        found += self.searches
        seen, out = set(), []
        for s in found:
            key = (" ".join(s.what.lower().split()), (s.where or "").lower())
            if key not in seen:
                seen.add(key)
                out.append(s)
        return out


class SourcesConfig(BaseModel):
    request_delay_seconds: float = Field(1.0, ge=0)
    greenhouse: list[BoardCompany] = []
    lever: list[BoardCompany] = []
    ashby: list[BoardCompany] = []
    workable: list[BoardCompany] = []  # slug: the account in apply.workable.com/{slug}
    smartrecruiters: list[BoardCompany] = []  # slug: jobs.smartrecruiters.com/{slug}
    adzuna: AdzunaConfig = AdzunaConfig()


class Skills(BaseModel):
    strong: list[str] = []
    good: list[str] = []
    basic: list[str] = []

    def all(self) -> list[str]:
        return [*self.strong, *self.good, *self.basic]


class Candidate(BaseModel):
    """Only skills, experience_years, experience_summary and target_roles go to an AI provider."""

    experience_years: float | None = None
    min_ctc_lpa: float | None = None  # local only
    target_ctc_lpa: float | None = None  # local only
    notice_period_days: int | None = None  # local only
    skills: Skills = Skills()
    experience_summary: str = ""
    target_roles: list[str] = []
    resume_text: str = ""  # local only; for Phase 3 drafts, never sent for scoring


DEFAULT_TITLE_KEYWORDS = (
    "python", "backend", "back-end", "back end", "django", "fastapi", "flask",
    "software engineer", "software developer", "sde", "developer", "programmer",
    "ai engineer", "genai", "llm", "ml engineer", "full stack", "fullstack",
    "platform engineer", "api", "member of technical staff", "product engineer",
    "forward deployed",
)  # fmt: skip
DEFAULT_EXCLUDED_TITLE_WORDS = (
    "java", ".net", "php", "android", "ios", "flutter", "react native", "frontend",
    "front-end", "qa", "test", "sdet", "devops", "sales", "support",
    "director", "intern", "data analyst", "salesforce", "sap",
    "scientist", "research", "researcher",
)  # fmt: skip


class Filters(BaseModel):
    max_age_days: int = Field(14, ge=1)
    max_min_experience: int = Field(4, ge=0)
    locations: list[str] = ["Mumbai", "Navi Mumbai", "Thane", "Pune"]
    allow_remote_india: bool = True
    # Title rule, whole words, any case. Exclude wins when both match. A rejected job
    # gets the reason "title_keyword" and can be restored. Senior, lead, staff, architect
    # and manager are not here: rules.senior_title_reason lets them pass when the stated
    # range starts at 3 years or less (STRATEGY section 3).
    excluded_title_words: list[str] = list(DEFAULT_EXCLUDED_TITLE_WORDS)
    # If not empty, a title must contain one of these. Saves AI calls on unrelated roles.
    title_keywords: list[str] = list(DEFAULT_TITLE_KEYWORDS)
    blocked_companies: list[str] = []


class ScoringConfig(BaseModel):
    min_score: int = Field(65, ge=0, le=100)
    max_jobs_per_run: int = Field(60, ge=1)
    delay_seconds: float = Field(8.0, ge=0)  # pause between AI calls to one provider
    description_chars: int = Field(4000, ge=500)
    # Rough jobs (partial description) are capped so Full jobs rank first on a similar match.
    rough_max_score: int = Field(75, ge=0, le=100)


HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class ScheduleConfig(BaseModel):
    """Times in Asia/Kolkata (the TZ setting). PRD section 5."""

    nightly: str = Field("02:00", pattern=HHMM)
    morning: str = Field("08:30", pattern=HHMM)
    evening: str = Field("21:00", pattern=HHMM)
    sunday: str = Field("11:00", pattern=HHMM)


class Profile(BaseModel):
    sources: SourcesConfig = SourcesConfig()
    candidate: Candidate = Candidate()
    filters: Filters = Filters()
    scoring: ScoringConfig = ScoringConfig()
    schedule: ScheduleConfig = ScheduleConfig()


def load_profile(path: Path = PROFILE_PATH) -> Profile:
    if not path.exists():
        raise FileNotFoundError(f"Create {path} first (see the comments in the sample).")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Profile.model_validate(data)
