"""Indeed job alert emails (sender: donotreply@jobalert.indeed.com).

Each job in the plain-text part is one block:
    Title
    Company - Location
    [salary] [badges such as "Easily apply"]
    Snippet
    Age ("2 days ago", "Just posted")
    Link containing jk=<job key>
"""

import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from app.parsers.base import AlertEmail
from app.sources.base import RawJob

AGE = re.compile(
    r"^(?:just posted|today|(?P<n>\d+)\+?\s*(?P<unit>hour|day)s?\s+ago)$", re.IGNORECASE
)
SALARY = re.compile(r"₹|\b(?:a|an|per) (?:month|year|hour|week|day)\b", re.IGNORECASE)
LINK = re.compile(r"^https?://[^\s]*[?&]jk=([0-9a-f]+)", re.IGNORECASE)


def _posted_at(age_line: str, received_at: datetime | None) -> datetime | None:
    match = AGE.match(age_line.strip())
    if not match or received_at is None:
        return None
    if not match.group("n"):
        return received_at
    delta = timedelta(**{f"{match.group('unit').lower()}s": int(match.group("n"))})
    return received_at - delta


def _clean_link(url: str, job_key: str) -> str:
    """Drop personal tracking tokens; keep a plain link the user can open."""
    host = urlsplit(url).netloc or "in.indeed.com"
    return f"https://{host}/viewjob?jk={job_key}"


def _parse_block(lines: list[str], received_at: datetime | None) -> RawJob | None:
    if len(lines) < 4:
        return None
    link = LINK.match(lines[-1])
    if not link:
        return None
    title, company_line, *middle = lines[:-1]
    company, _, location = company_line.rpartition(" - ")
    if not company:
        company, location = company_line, ""

    age_line = next((m for m in middle if AGE.match(m.strip())), None)
    salary = next((m for m in middle if SALARY.search(m) and len(m) < 60), None)
    rest = [m for m in middle if m not in (age_line, salary)]
    snippet = max(rest, key=len) if rest else None
    if snippet is not None and len(snippet) < 40:
        snippet = None  # only badges such as "Easily apply" were left

    return RawJob(
        source="indeed",
        external_id=link.group(1),
        title=title.strip(),
        company=company.strip(),
        url=_clean_link(lines[-1], link.group(1)),
        location=location.strip() or None,
        description=snippet.replace("\\*", "*").strip() if snippet else None,
        description_level="partial",
        posted_at=_posted_at(age_line, received_at) if age_line else None,
        salary_text=salary.strip() if salary else None,
        apply_type="job_board",
    )


def parse(email: AlertEmail) -> list[RawJob]:
    jobs = []
    for block in re.split(r"\n\s*\n", email.text):
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        job = _parse_block(lines, email.received_at)
        if job is not None:
            jobs.append(job)
    return jobs
