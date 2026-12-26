"""hirist.com alert emails (sender: info@hirist.com). They are HTML only.

Three layouts, from real samples:
1. Digest ("Jobs recommended for you"): each job is a link around
       <p class="job-title-cell">Title</p>
       <p class="meta-cell">Company · 3-5 Yrs · City</p>
   Course adverts use other classes and are skipped.
2. Weekly list: <li>DD/MM - <a>[Company - ]Title (3-5 yrs)</a> - City</li>
3. One job ("New job match", "... - Apply Now"): a card with title, company,
   skill tags, Location and Experience, followed by the whole job description.
   With a description of FULL_DESCRIPTION_CHARS or more, the job counts as Full.

Links go through hirist's click tracker. The hirist.com job address inside is
decoded from the link text only, never requested, and its tracking and sign-in
parameters are dropped. Course and app links are ignored.
"""

import html as html_lib
import re
from datetime import datetime
from urllib.parse import unquote

from app.parsers.base import AlertEmail
from app.sources.base import RawJob
from app.sources.text import html_to_text

BASE = "https://www.hirist.com/j/"
JOB_PATH = re.compile(r"hirist\.(?:com|tech)/j/([a-z0-9-]*?-?(\d{5,}))(?=[?&#/\"'\s]|$)", re.I)
JOB_ID_PARAM = re.compile(r"[?&]jobId=(\d+)", re.I)
ANCHOR = re.compile(r"<a\b[^>]*?href=\"([^\"]+)\"[^>]*>(.*?)</a>", re.I | re.S)
DIGEST_CARD = re.compile(
    r"<a\b[^>]*?href=\"([^\"]+)\"[^>]*>\s*"
    r"<p[^>]*class=\"job-title-cell\"[^>]*>(.*?)</p>\s*"
    r"<p[^>]*class=\"meta-cell\"[^>]*>(.*?)</p>",
    re.I | re.S,
)
LIST_ITEM = re.compile(
    r"<li[^>]*>\s*(\d{1,2})/(\d{1,2})\s*-\s*(.*?)<a\b[^>]*?href=\"([^\"]+)\"[^>]*>(.*?)</a>(.*?)</li>",
    re.I | re.S,
)
YEARS = re.compile(r"(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s*(?:yrs?|years?)", re.I)
TRAILING_YEARS = re.compile(
    r"\s*\(\s*\d{1,2}\s*(?:-|–|to)\s*\d{1,2}\s*(?:yrs?|years?)\s*\)\s*$", re.I
)
PREMIUM = re.compile(r"^\s*\[premium\]\s*:?\s*", re.I)
# A first part that names a role is part of the title, not a company.
ROLE_WORDS = re.compile(
    r"\b(engineer|developer|analyst|manager|scientist|consultant|architect|lead|designer|"
    r"tester|specialist|intern|administrator|sde|devops|programmer|head|director|"
    r"associate|executive|officer|expert|trainee)s?\b",
    re.I,
)
SKILL_TAG = re.compile(r"<span[^>]*class=\"skill-tag-dark\"[^>]*>(.*?)</span>", re.I | re.S)
DESCRIPTION_END = re.compile(
    r"^(apply now|apply →|applies are a click away|you are receiving this email)", re.I
)
NOISE_LINE = re.compile(r"^early applicants are", re.I)
UNKNOWN_COMPANY = "Unknown company"
FULL_DESCRIPTION_CHARS = 600


def _text(fragment: str) -> str:
    plain = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html_lib.unescape(plain)).strip()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def job_link(href: str, title: str = "") -> tuple[str, str] | None:
    """(job id, clean link) from a tracked hirist link, or None for other links.
    A link with only a jobId gets hirist's usual 'title-id' address."""
    decoded = unquote(href)
    path = JOB_PATH.search(decoded)
    if path:
        return path.group(2), BASE + path.group(1).lower()
    job_id = JOB_ID_PARAM.search(decoded)
    if job_id:
        name = slug(title)
        return job_id.group(1), BASE + (f"{name}-" if name else "") + job_id.group(1)
    return None


def _years_text(text: str) -> str | None:
    match = YEARS.search(text)
    return f"Experience: {match.group(1)}-{match.group(2)} years" if match else None


def _posted_at(day: str, month: str, received_at: datetime | None) -> datetime | None:
    if received_at is None:
        return None
    try:
        posted = received_at.replace(month=int(month), day=int(day))
    except ValueError:
        return None
    if posted > received_at:  # a December job in a January email
        posted = posted.replace(year=posted.year - 1)
    return posted


def _job(job_id: str, url: str, title: str, company: str, **extra: object) -> RawJob:
    extra.setdefault("description_level", "partial")
    return RawJob(
        source="hirist",
        external_id=job_id,
        title=title,
        company=company or UNKNOWN_COMPANY,
        url=url,
        apply_type="job_board",
        **extra,  # type: ignore[arg-type]
    )


def _digest(html: str) -> list[RawJob]:
    jobs = []
    for href, title_html, meta_html in DIGEST_CARD.findall(html):
        link = job_link(href)
        if link is None:
            continue
        parts = [p.strip() for p in _text(meta_html).split("·") if p.strip()]
        company = parts[0] if parts else ""
        years = next((p for p in parts if YEARS.search(p)), None)
        rest = [p for p in parts[1:] if p is not years]
        jobs.append(
            _job(
                *link,
                title=_text(title_html),
                company=company,
                location=rest[-1] if rest else None,
                description=_years_text(years) if years else None,
            )
        )
    return jobs


def _split_company(anchor_text: str) -> tuple[str, str]:
    """'Draup - Data Analyst' -> ('Draup', 'Data Analyst'); 'Business Analyst - X' has none."""
    first, sep, rest = anchor_text.partition(" - ")
    if sep and not ROLE_WORDS.search(first):
        return first.strip(), rest.strip()
    return "", anchor_text.strip()


def _weekly_list(html: str, received_at: datetime | None) -> list[RawJob]:
    jobs = []
    for day, month, _before, href, anchor_html, after in LIST_ITEM.findall(html):
        link = job_link(href)
        if link is None:
            continue
        anchor = PREMIUM.sub("", _text(anchor_html))
        company, title = _split_company(TRAILING_YEARS.sub("", anchor))
        location = _text(after).lstrip("-– ").strip() or None
        jobs.append(
            _job(
                *link,
                title=title,
                company=company,
                location=location,
                description=_years_text(anchor),
                posted_at=_posted_at(day, month, received_at),
            )
        )
    return jobs


def _labelled(lines: list[str], label: str) -> str | None:
    """'Location: Pune' on one line, or 'Location' then 'Pune' on the next."""
    for i, line in enumerate(lines):
        match = re.match(rf"^{label}\s*:?\s*(.*)$", line, re.I)
        if match:
            value = match.group(1).strip() or (lines[i + 1] if i + 1 < len(lines) else "")
            return value.strip() or None
    return None


def _single(html: str) -> list[RawJob]:
    start = html.find('class="job-card-dark"')
    if start < 0:
        return []
    card = html[start:]
    heads = [_text(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", card[:6000], re.I | re.S)]
    heads = [h for h in heads if h]
    if len(heads) < 2:
        return []
    title, company = heads[0], heads[1]
    links = (job_link(href, title) for href, _ in ANCHOR.findall(html))
    link = next((found for found in links if found), None)
    if link is None:
        return []
    skills = [_text(s) for s in SKILL_TAG.findall(card)]

    lines = [ln.strip() for ln in (html_to_text(card) or "").splitlines() if ln.strip()]
    location = _labelled(lines, "Location")
    years = _labelled(lines, "Experience")
    apply_at = next((i for i, ln in enumerate(lines) if DESCRIPTION_END.match(ln)), len(lines))
    body = []
    for line in lines[apply_at + 1 :]:
        if DESCRIPTION_END.match(line):
            break
        if not NOISE_LINE.match(line):
            body.append(line)

    header = [f"Skills: {', '.join(skills)}"] if skills else []
    if years:
        header.append(_years_text(years) or f"Experience: {years}")
    description = "\n".join(header + body).strip() or None
    full = len("\n".join(body)) >= FULL_DESCRIPTION_CHARS
    return [
        _job(
            *link,
            title=title,
            company=company,
            location=location,
            description=description,
            description_level="full" if full else "partial",
        )
    ]


def parse(email: AlertEmail) -> list[RawJob]:
    html = email.html
    if not html:
        return []
    if 'class="job-title-cell"' in html:
        jobs = _digest(html)
    elif LIST_ITEM.search(html):
        jobs = _weekly_list(html, email.received_at)
    else:
        jobs = _single(html)
    unique: dict[str, RawJob] = {}
    for job in jobs:
        unique.setdefault(job.external_id or job.url, job)
    return list(unique.values())
