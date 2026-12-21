"""Ashby public job posting API. Docs: https://developers.ashbyhq.com/docs/public-job-posting-api"""

import time
from datetime import datetime
from typing import Any

import httpx

from app.profile import BoardCompany
from app.sources.base import RawJob, SourceResult
from app.sources.http import get_json, safe_error
from app.sources.text import html_to_text

URL = "https://api.ashbyhq.com/posting-api/job-board/{slug}"


def _external_id(item: dict[str, Any]) -> str:
    # Ashby's docs omit `id`, but live responses have it; fall back to the URL's last part.
    return str(item.get("id") or item["jobUrl"].rstrip("/").rsplit("/", 1)[-1])


def _location(item: dict[str, Any]) -> str | None:
    location = item.get("location")
    remote = item.get("workplaceType") == "Remote" or (
        item.get("isRemote") and item.get("workplaceType") is None
    )
    if remote and "remote" not in (location or "").lower():
        return f"{location} (Remote)" if location else "Remote"
    return location


def parse_ashby(payload: dict[str, Any], company: BoardCompany) -> list[RawJob]:
    jobs = []
    for item in payload.get("jobs", []):
        if item.get("isListed") is False:
            continue
        published = item.get("publishedAt")
        compensation = item.get("compensation") or {}
        jobs.append(
            RawJob(
                source="ashby",
                external_id=f"{company.slug}:{_external_id(item)}",
                title=item["title"].strip(),
                company=company.name or company.slug,
                url=item["jobUrl"],
                location=_location(item),
                description=item.get("descriptionPlain")
                or html_to_text(item.get("descriptionHtml")),
                description_level="full",
                posted_at=datetime.fromisoformat(published) if published else None,
                salary_text=compensation.get("scrapeableCompensationSalarySummary"),
            )
        )
    return jobs


class AshbySource:
    name = "ashby"

    def __init__(self, client: httpx.Client, companies: list[BoardCompany], delay: float) -> None:
        self.client, self.companies, self.delay = client, companies, delay

    def fetch(self) -> SourceResult:
        result = SourceResult()
        for i, company in enumerate(self.companies):
            if i:
                time.sleep(self.delay)
            try:
                url = URL.format(slug=company.slug)
                payload = get_json(self.client, url, {"includeCompensation": "true"})
                result.jobs.extend(parse_ashby(payload, company))
            except Exception as exc:
                result.errors[f"ashby:{company.slug}"] = safe_error(exc)
        return result
