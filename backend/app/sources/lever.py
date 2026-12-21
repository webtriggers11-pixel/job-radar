"""Lever Postings API. Docs: https://github.com/lever/postings-api"""

import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.profile import BoardCompany
from app.sources.base import RawJob, SourceResult
from app.sources.http import get_json, safe_error
from app.sources.text import html_to_text, join_text

BASE_URLS = {
    "global": "https://api.lever.co/v0/postings/{slug}",
    "eu": "https://api.eu.lever.co/v0/postings/{slug}",
}
PAGE_SIZE = 100


def _salary(item: dict[str, Any]) -> str | None:
    rng = item.get("salaryRange")
    if not rng or rng.get("min") is None:
        return None
    interval = (rng.get("interval") or "").replace("-", " ")
    return f"{rng.get('currency', '')} {rng['min']}-{rng.get('max', '')} {interval}".strip()


def _location(item: dict[str, Any]) -> str | None:
    location = (item.get("categories") or {}).get("location")
    if item.get("workplaceType") == "remote" and "remote" not in (location or "").lower():
        return f"{location} (Remote)" if location else "Remote"
    return location


def parse_lever(payload: list[dict[str, Any]], company: BoardCompany) -> list[RawJob]:
    jobs = []
    for item in payload:
        lists = [
            join_text(entry.get("text"), html_to_text(entry.get("content")))
            for entry in item.get("lists") or []
        ]
        created = item.get("createdAt")
        jobs.append(
            RawJob(
                source="lever",
                external_id=f"{company.slug}:{item['id']}",
                title=item["text"].strip(),
                company=company.name or company.slug,
                url=item["hostedUrl"],
                location=_location(item),
                description=join_text(
                    item.get("descriptionPlain"), *lists, item.get("additionalPlain")
                ),
                description_level="full",
                posted_at=datetime.fromtimestamp(created / 1000, UTC) if created else None,
                salary_text=_salary(item),
            )
        )
    return jobs


class LeverSource:
    name = "lever"

    def __init__(self, client: httpx.Client, companies: list[BoardCompany], delay: float) -> None:
        self.client, self.companies, self.delay = client, companies, delay

    def _fetch_company(self, company: BoardCompany) -> list[dict[str, Any]]:
        url = BASE_URLS[company.region].format(slug=company.slug)
        items: list[dict[str, Any]] = []
        while True:
            params = {"mode": "json", "skip": len(items), "limit": PAGE_SIZE}
            page = get_json(self.client, url, params)
            items.extend(page)
            if len(page) < PAGE_SIZE:
                return items
            time.sleep(self.delay)

    def fetch(self) -> SourceResult:
        result = SourceResult()
        for i, company in enumerate(self.companies):
            if i:
                time.sleep(self.delay)
            try:
                result.jobs.extend(parse_lever(self._fetch_company(company), company))
            except Exception as exc:
                result.errors[f"lever:{company.slug}"] = safe_error(exc)
        return result
