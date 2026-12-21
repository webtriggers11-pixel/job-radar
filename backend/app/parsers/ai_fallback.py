"""AI extraction when a layout parser finds no jobs in an alert email.

Privacy and safety:
  - Links are replaced by [L1], [L2]... before the text leaves the server, so
    personal tracking tokens are never sent. Email addresses are removed.
  - The model can only point at a link number; we map it back. So only links
    that exist in the email are ever accepted.
  - The text is untrusted; the prompt (task 1.4) puts it between delimiters.
"""

import re
from collections.abc import Callable
from typing import Any

from app.parsers.base import URL_PATTERN, AlertEmail
from app.sources.base import RawJob

EMAIL_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LINK_TOKEN = re.compile(r"^\[L(\d+)\]$")

# Takes cleaned email text; returns [{"title", "company", "location", "link"}].
# The Groq/Gemini implementation is added with the LLM client in task 1.4.
Extractor = Callable[[str], list[dict[str, Any]]]


def prepare_text(text: str) -> tuple[str, list[str]]:
    """Replace links with numbered tokens and drop email addresses."""
    links: list[str] = []

    def token(match: re.Match[str]) -> str:
        links.append(match.group(0))
        return f"[L{len(links)}]"

    cleaned = URL_PATTERN.sub(token, text)
    return EMAIL_ADDRESS.sub("[email]", cleaned), links


def extract_with_ai(email: AlertEmail, site: str, extractor: Extractor) -> list[RawJob]:
    text, links = prepare_text(email.text)
    jobs = []
    for item in extractor(text):
        if not isinstance(item, dict):
            continue
        match = LINK_TOKEN.match(str(item.get("link", "")).strip())
        title = str(item.get("title") or "").strip()
        company = str(item.get("company") or "").strip()
        if not (match and title and company):
            continue
        index = int(match.group(1)) - 1
        if not 0 <= index < len(links) or links[index] not in email.links:
            continue  # the model invented a link
        location = str(item.get("location") or "").strip() or None
        jobs.append(
            RawJob(
                source=site,
                external_id=None,  # matched on company, title and city instead
                title=title[:500],
                company=company[:255],
                url=links[index],
                location=location,
                apply_type="job_board",
            )
        )
    return jobs
