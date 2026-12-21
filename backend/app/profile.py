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


class Profile(BaseModel):
    sources: SourcesConfig = SourcesConfig()


def load_profile(path: Path = PROFILE_PATH) -> Profile:
    if not path.exists():
        raise FileNotFoundError(f"Create {path} first (see the comments in the sample).")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Profile.model_validate(data)
