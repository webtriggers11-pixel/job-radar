"""RawJob, the shared shape every source returns, and the Source interface."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

DescriptionLevel = Literal["full", "partial"]
ApplyType = Literal["job_board", "company_site", "email"]


@dataclass(frozen=True)
class RawJob:
    source: str
    external_id: str | None
    title: str
    company: str
    url: str
    location: str | None = None
    description: str | None = None
    description_level: DescriptionLevel = "partial"
    posted_at: datetime | None = None
    salary_text: str | None = None
    apply_type: ApplyType = "company_site"


@dataclass
class SourceResult:
    jobs: list[RawJob] = field(default_factory=list)
    # Real failures only. key: "source" or "source:company"; value: short, secret-free message
    errors: dict[str, str] = field(default_factory=dict)
    # Not failures (a limit reached, emails skipped): key: source name; value: short text
    notes: dict[str, str] = field(default_factory=dict)


class Source(Protocol):
    name: str

    def fetch(self) -> SourceResult: ...
