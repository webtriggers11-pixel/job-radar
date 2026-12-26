"""Adzuna search API for India. Docs: https://developer.adzuna.com/docs/search

Descriptions are snippets (about 500 characters), so jobs are marked `partial`.
Allowed under Adzuna's terms for personal job search.
"""

import time
from datetime import datetime
from typing import Any

import httpx

from app.profile import AdzunaConfig
from app.sources.base import RawJob, SourceResult
from app.sources.http import get_json, safe_error
from app.sources.text import html_to_text

URL = "https://api.adzuna.com/v1/api/jobs/in/search/{page}"


def _salary(item: dict[str, Any]) -> str | None:
    low, high = item.get("salary_min"), item.get("salary_max")
    if low is None and high is None:
        return None
    text = "-".join(str(round(v)) for v in (low, high) if v is not None) + " INR"
    return text + " (estimated)" if str(item.get("salary_is_predicted")) == "1" else text


def parse_adzuna(payload: dict[str, Any]) -> list[RawJob]:
    jobs = []
    for item in payload.get("results", []):
        created = item.get("created")
        jobs.append(
            RawJob(
                source="adzuna",
                external_id=str(item["id"]),
                title=html_to_text(item["title"]) or item["title"],
                company=(item.get("company") or {}).get("display_name") or "Unknown company",
                url=item["redirect_url"],
                location=(item.get("location") or {}).get("display_name"),
                description=html_to_text(item.get("description")),
                description_level="partial",
                posted_at=datetime.fromisoformat(created) if created else None,
                salary_text=_salary(item),
                apply_type="job_board",
            )
        )
    return jobs


class AdzunaSource:
    name = "adzuna"

    def __init__(
        self, client: httpx.Client, config: AdzunaConfig, app_id: str, app_key: str, delay: float
    ) -> None:
        self.client, self.config, self.delay = client, config, delay
        self._auth = {"app_id": app_id, "app_key": app_key}

    def _params(self, what: str, where: str | None) -> dict[str, Any]:
        params: dict[str, Any] = {
            **self._auth,
            "what": what,
            "max_days_old": self.config.max_days_old,
            "results_per_page": self.config.results_per_page,
            "sort_by": "date",
            "content-type": "application/json",
        }
        if where:
            params["where"] = where
        return params

    def fetch(self) -> SourceResult:
        result = SourceResult()
        requests = 0
        for search in self.config.all_searches():
            for page in range(1, self.config.max_pages + 1):
                if requests >= self.config.max_requests:
                    result.errors["adzuna"] = f"stopped at {requests} requests (max_requests)"
                    return result
                if requests:
                    time.sleep(self.delay)
                requests += 1
                key = f"adzuna:{search.what}@{search.where or 'India'}:p{page}"
                try:
                    params = self._params(search.what, search.where)
                    payload = get_json(self.client, URL.format(page=page), params)
                except Exception as exc:
                    result.errors[key] = safe_error(exc)
                    break
                jobs = parse_adzuna(payload)
                result.jobs.extend(jobs)
                if len(jobs) < self.config.results_per_page:
                    break
        return result
