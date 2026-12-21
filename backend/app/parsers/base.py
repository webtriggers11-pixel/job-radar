"""Alert email model and parser choice. Email text is untrusted: we only read it.

Parsers are chosen from the original sender and subject. Rules come from real
samples only; never guess sender addresses for sites without samples.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime

from app.sources.base import RawJob
from app.sources.text import html_to_text

URL_PATTERN = re.compile(r"https?://[^\s<>\"')\]]+")
HREF_PATTERN = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


@dataclass(frozen=True)
class AlertEmail:
    message_id: str
    sender: str  # lowercase address only
    subject: str
    received_at: datetime | None
    text: str
    links: frozenset[str] = field(default_factory=frozenset)


Parser = Callable[[AlertEmail], list[RawJob]]


def _body_text(message: EmailMessage) -> tuple[str, str]:
    plain = message.get_body(preferencelist=("plain",))
    html_part = message.get_body(preferencelist=("html",))
    html = html_part.get_content() if html_part else ""
    text = plain.get_content() if plain else (html_to_text(html) or "")
    return text, html


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None  # malformed Date header: treat as unknown


def read_email(raw: bytes) -> AlertEmail:
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if not isinstance(message, EmailMessage):
        raise TypeError("not an email message")
    text, html = _body_text(message)
    links = set(URL_PATTERN.findall(text)) | set(HREF_PATTERN.findall(html))
    return AlertEmail(
        message_id=str(message.get("Message-ID", "")).strip(),
        sender=parseaddr(str(message.get("From", "")))[1].lower(),
        subject=str(message.get("Subject", "")).strip(),
        received_at=_parse_date(message.get("Date")),
        text=text,
        links=frozenset(links),
    )


# Sender domain per site, from real samples only. Gmail is searched for these,
# so other mail in the inbox is never downloaded.
ALERT_SENDER_DOMAINS: dict[str, str] = {
    "indeed": "jobalert.indeed.com",
}


def site_for(email: AlertEmail) -> str | None:
    """Which job site sent this alert."""
    for site, domain in ALERT_SENDER_DOMAINS.items():
        if email.sender.endswith("@" + domain):
            return site
    return None


def get_parser(site: str) -> Parser:
    from app.parsers import indeed

    parsers: dict[str, Parser] = {"indeed": indeed.parse}
    return parsers[site]
