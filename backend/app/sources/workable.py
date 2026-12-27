"""Workable public job list, one request per company.

Docs: https://workable.readme.io/reference/jobs-1 (GET /api/accounts/{subdomain}, no key;
details=true adds the description). Checked 27 Dec 2026: www.workable.com redirects to
apply.workable.com/api/v1/widget/accounts/{subdomain}, which answers for live accounts.
"""

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.profile import BoardCompany
from app.sources.base import RawJob, SourceResult
from app.sources.http import get_json, safe_error
from app.sources.text import html_to_text

URL = "https://www.workable.com/api/accounts/{slug}"


def _location(item: dict[str, Any]) -> str | None:
    place = ", ".join(p for p in (item.get("city"), item.get("state"), item.get("country")) if p)
    remote = item.get("telecommuting") or item.get("workplace_type") == "remote"
    if remote and "remote" not in place.lower():
        return f"{place} (Remote)" if place else "Remote"
    return place or None


def _posted(item: dict[str, Any]) -> datetime | None:
    value = item.get("published_on") or item.get("created_at")
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=UTC)
    except ValueError:
        return None


def in_india_or_remote(item: dict[str, Any]) -> bool:
    """An account can list jobs worldwide (one recruiter account had 1,384); keep India
    and remote ones, as the SmartRecruiters source asks for India only."""
    countries = {(item.get("country") or "").lower()}
    countries |= {(loc.get("country") or "").lower() for loc in item.get("locations") or []}
    return "india" in countries or bool(item.get("telecommuting"))


def parse_workable(
    payload: dict[str, Any], company: BoardCompany, since: datetime | None = None
) -> list[RawJob]:
    """`since`: skip postings published before it (unknown dates are kept)."""
    jobs = []
    for item in payload.get("jobs", []):
        posted = _posted(item)
        if not in_india_or_remote(item) or (since and posted and posted < since):
            continue
        description = html_to_text(item.get("description"))
        jobs.append(
            RawJob(
                source="workable",
                external_id=f"{company.slug}:{item['shortcode']}",
                title=item["title"].strip(),
                company=company.name or payload.get("name") or company.slug,
                url=item.get("url") or item.get("shortlink") or "",
                location=_location(item),
                description=description,
                description_level="full" if description else "partial",
                posted_at=posted,
            )
        )
    return jobs


class WorkableSource:
    name = "workable"

    def __init__(
        self,
        client: httpx.Client,
        companies: list[BoardCompany],
        delay: float,
        *,
        max_days_old: int = 14,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.client, self.companies, self.delay = client, companies, delay
        self.max_days_old, self.now = max_days_old, now

    def fetch(self) -> SourceResult:
        result = SourceResult()
        for i, company in enumerate(self.companies):
            if i:
                time.sleep(self.delay)
            try:
                url = URL.format(slug=company.slug)
                payload = get_json(self.client, url, {"details": "true"})
                since = self.now() - timedelta(days=self.max_days_old)
                result.jobs.extend(parse_workable(payload, company, since))
            except Exception as exc:
                result.errors[f"workable:{company.slug}"] = safe_error(exc)
        return result
