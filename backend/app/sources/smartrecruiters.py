"""SmartRecruiters public Posting API (no key for public postings).

Docs: https://developers.smartrecruiters.com/docs/posting-api (checked 27 Dec 2026).
The list has no description, so each kept posting needs a second request. To stay
small: only postings in India from the last `max_days_old` days, and descriptions only
for titles the filter would let through (`wanted`), at most MAX_DETAILS per company.
Other postings are saved without a description, so the filter turns them down and they
still show on the Not a match page. Limit: 10 requests a second; we wait `delay`.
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

LIST_URL = "https://api.smartrecruiters.com/v1/companies/{slug}/postings"
DETAIL_URL = "https://api.smartrecruiters.com/v1/companies/{slug}/postings/{id}"
COUNTRY = "in"
PAGE_SIZE = 100  # the API's maximum
MAX_PAGES = 5
MAX_DETAILS = 40
SECTIONS = ("jobDescription", "qualifications", "additionalInformation")  # not the company blurb


def _location(item: dict[str, Any]) -> str | None:
    loc = item.get("location") or {}
    place = ", ".join(p for p in (loc.get("city"), loc.get("region")) if p) or None
    country = "India" if (loc.get("country") or "").lower() == "in" else loc.get("country")
    place = ", ".join(p for p in (place, country) if p) or None
    if loc.get("remote"):
        return f"{place} (Remote)" if place else "Remote"
    return place


def _posted(item: dict[str, Any]) -> datetime | None:
    value = item.get("releasedDate")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def description_of(detail: dict[str, Any]) -> str | None:
    sections = (detail.get("jobAd") or {}).get("sections") or {}
    parts = [html_to_text((sections.get(name) or {}).get("text")) for name in SECTIONS]
    text = "\n\n".join(p for p in parts if p)
    return text or None


def to_raw_job(
    item: dict[str, Any], company: BoardCompany, detail: dict[str, Any] | None
) -> RawJob:
    description = description_of(detail) if detail else None
    source = detail or item
    url = (
        source.get("postingUrl")
        or source.get("applyUrl")
        or (f"https://jobs.smartrecruiters.com/{company.slug}/{item['id']}")
    )
    return RawJob(
        source="smartrecruiters",
        external_id=f"{company.slug}:{item['id']}",
        title=item["name"].strip(),
        company=company.name or (item.get("company") or {}).get("name") or company.slug,
        url=url,
        location=_location(item),
        description=description,
        description_level="full" if description else "partial",
        posted_at=_posted(item),
    )


class SmartRecruitersSource:
    name = "smartrecruiters"

    def __init__(
        self,
        client: httpx.Client,
        companies: list[BoardCompany],
        delay: float,
        *,
        wanted: Callable[[str], bool] = lambda title: True,
        max_days_old: int = 14,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.client, self.companies, self.delay = client, companies, delay
        self.wanted, self.max_days_old, self.now = wanted, max_days_old, now

    def _list(self, company: BoardCompany) -> list[dict[str, Any]]:
        since = (self.now() - timedelta(days=self.max_days_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
        items: list[dict[str, Any]] = []
        for page in range(MAX_PAGES):
            params = {"country": COUNTRY, "releasedAfter": since, "limit": PAGE_SIZE,
                      "offset": page * PAGE_SIZE}  # fmt: skip
            payload = get_json(self.client, LIST_URL.format(slug=company.slug), params)
            content = payload.get("content", [])
            items.extend(content)
            if len(items) >= payload.get("totalFound", 0) or len(content) < PAGE_SIZE:
                break
            time.sleep(self.delay)
        return items

    def fetch(self) -> SourceResult:
        result = SourceResult()
        capped = []
        for i, company in enumerate(self.companies):
            if i:
                time.sleep(self.delay)
            try:
                details = 0
                for item in self._list(company):
                    detail = None
                    if self.wanted(item["name"]) and details < MAX_DETAILS:
                        time.sleep(self.delay)
                        url = DETAIL_URL.format(slug=company.slug, id=item["id"])
                        detail = get_json(self.client, url)
                        details += 1
                    elif self.wanted(item["name"]):
                        capped.append(company.slug)
                    result.jobs.append(to_raw_job(item, company, detail))
            except Exception as exc:
                result.errors[f"smartrecruiters:{company.slug}"] = safe_error(exc)
        if capped:
            names = ", ".join(sorted(set(capped)))
            result.notes["smartrecruiters"] = (
                f"descriptions read for the first {MAX_DETAILS} matching jobs only ({names})"
            )
        return result
