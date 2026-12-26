"""LinkedIn job alert emails (sender: jobalerts-noreply@linkedin.com).

The plain-text part has one block per job, blocks separated by a line of dashes:
    [Hi <name>, / <Company> is hiring for a <Title> role ...]   (first block only)
    Title
    Company
    Location
    <blank line>
    [insights: "1 school alum", "This company is actively hiring", ...]
    View job: https://www.linkedin.com/comm/jobs/view/<job id>/?<tracking>

The email has no description, so every job is Rough. The link is rebuilt from the
job id only: the tracking and sign-in tokens in the email link are dropped.
"""

import re

from app.parsers.base import AlertEmail
from app.sources.base import RawJob

BLOCK_SEPARATOR = re.compile(r"\n\s*-{10,}\s*\n")
VIEW_JOB = re.compile(r"^View job:\s*https?://\S*linkedin\.com/(?:comm/)?jobs/view/(\d+)", re.I)


def _paragraphs(lines: list[str]) -> list[list[str]]:
    out: list[list[str]] = [[]]
    for line in lines:
        if line.strip():
            out[-1].append(line.strip())
        elif out[-1]:
            out.append([])
    return [p for p in out if p]


def _parse_block(block: str) -> RawJob | None:
    lines = block.splitlines()
    view_at = next((i for i, line in enumerate(lines) if VIEW_JOB.match(line.strip())), None)
    if view_at is None:
        return None
    job_id = VIEW_JOB.match(lines[view_at].strip()).group(1)  # type: ignore[union-attr]
    paragraphs = _paragraphs(lines[:view_at])
    # The last paragraph holds the insights; title, company and location come before it.
    card = next((p for p in reversed(paragraphs[:-1]) if len(p) >= 2), None)
    if card is None:
        return None
    if len(card) == 2:
        title, company, location = card[0], card[1], None
    else:
        title, company, location = card[-3], card[-2], card[-1]
    return RawJob(
        source="linkedin",
        external_id=job_id,
        title=re.sub(r"\s+", " ", title),
        company=company,
        url=f"https://www.linkedin.com/jobs/view/{job_id}/",
        location=location,
        description=None,
        description_level="partial",
        apply_type="job_board",
    )


def parse(email: AlertEmail) -> list[RawJob]:
    jobs: list[RawJob] = []
    seen: set[str] = set()
    for block in BLOCK_SEPARATOR.split(email.text):
        job = _parse_block(block)
        if job is not None and job.external_id not in seen:
            seen.add(job.external_id or "")
            jobs.append(job)
    return jobs
