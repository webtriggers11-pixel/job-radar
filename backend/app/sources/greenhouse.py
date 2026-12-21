"""Greenhouse Job Board API. Docs: https://developers.greenhouse.io/job-board.html"""

import time
from datetime import datetime
from typing import Any

import httpx

from app.profile import BoardCompany
from app.sources.base import RawJob, SourceResult
from app.sources.http import get_json, safe_error
from app.sources.text import html_to_text

URL = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"


def parse_greenhouse(payload: dict[str, Any], company: BoardCompany) -> list[RawJob]:
    jobs = []
    for item in payload.get("jobs", []):
        posted = item.get("first_published") or item.get("updated_at")
        jobs.append(
            RawJob(
                source="greenhouse",
                external_id=f"{company.slug}:{item['id']}",
                title=item["title"].strip(),
                company=company.name or item.get("company_name") or company.slug,
                url=item["absolute_url"],
                location=(item.get("location") or {}).get("name"),
                description=html_to_text(item.get("content"), escaped=True),
                description_level="full",
                posted_at=datetime.fromisoformat(posted) if posted else None,
            )
        )
    return jobs


class GreenhouseSource:
    name = "greenhouse"

    def __init__(self, client: httpx.Client, companies: list[BoardCompany], delay: float) -> None:
        self.client, self.companies, self.delay = client, companies, delay

    def fetch(self) -> SourceResult:
        result = SourceResult()
        for i, company in enumerate(self.companies):
            if i:
                time.sleep(self.delay)
            try:
                payload = get_json(self.client, URL.format(slug=company.slug), {"content": "true"})
                result.jobs.extend(parse_greenhouse(payload, company))
            except Exception as exc:  # one company failing must not stop the others
                result.errors[f"greenhouse:{company.slug}"] = safe_error(exc)
        return result
