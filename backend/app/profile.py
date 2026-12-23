"""Loads backend/private/profile.yaml (git-ignored). Phase 1 keeps settings here."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

PROFILE_PATH = Path(__file__).resolve().parents[1] / "private" / "profile.yaml"


class BoardCompany(BaseModel):
    slug: str
    name: str | None = None
    region: Literal["global", "eu"] = "global"  # Lever only


class AdzunaSearch(BaseModel):
    what: str
    where: str | None = None


class AdzunaConfig(BaseModel):
    max_days_old: int = Field(10, ge=1)
    results_per_page: int = Field(50, ge=1, le=50)
    max_pages: int = Field(1, ge=1, le=5)
    searches: list[AdzunaSearch] = []


class SourcesConfig(BaseModel):
    request_delay_seconds: float = Field(1.0, ge=0)
    greenhouse: list[BoardCompany] = []
    lever: list[BoardCompany] = []
    ashby: list[BoardCompany] = []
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
)  # fmt: skip
DEFAULT_EXCLUDED_TITLE_WORDS = (
    "java", ".net", "php", "android", "ios", "flutter", "react native", "frontend",
    "front-end", "qa", "test", "sdet", "devops", "sales", "support", "manager",
    "director", "architect", "intern", "data analyst", "salesforce", "sap",
)  # fmt: skip


class Filters(BaseModel):
    max_age_days: int = Field(10, ge=1)
    max_min_experience: int = Field(4, ge=0)
    locations: list[str] = ["Mumbai", "Navi Mumbai", "Thane", "Pune"]
    allow_remote_india: bool = True
    # Title rule, whole words, any case. Exclude wins when both match. A rejected job
    # gets the reason "title_keyword" and can be restored.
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
