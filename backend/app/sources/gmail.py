"""Gmail alerts inbox over IMAP, using an app password (needs 2-Step Verification).

Only the dedicated alerts inbox is read. After the run has saved the jobs,
successfully parsed emails are moved to Trash; failed ones stay in the inbox.
The job links in the emails are never requested.
"""

import imaplib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from app.parsers.ai_fallback import Extractor, extract_with_ai
from app.parsers.base import (
    ALERT_SENDERS,
    AlertEmail,
    get_parser,
    imap_from,
    read_email,
    site_for,
)
from app.sources.base import RawJob, SourceResult

logger = logging.getLogger(__name__)

HOST = "imap.gmail.com"
TIMEOUT_SECONDS = 30
MAX_MESSAGES = 200
TRASH_FLAG = re.compile(rb'\(([^)]*\\Trash[^)]*)\) "[^"]*" "?([^"]+)"?$')


@dataclass
class ProcessedMessage:
    message_id: str
    site: str
    status: str  # parsed, parsed_ai, failed, unknown_sender
    jobs: int = 0
    uid: bytes | None = None


@dataclass
class GmailResult(SourceResult):
    processed: list[ProcessedMessage] = field(default_factory=list)
    uid_validity: bytes | None = None


Connect = Callable[[], imaplib.IMAP4]


def default_connect() -> imaplib.IMAP4:
    return imaplib.IMAP4_SSL(HOST, 993, timeout=TIMEOUT_SECONDS)


def process_email(
    email: AlertEmail, extractor: Extractor | None
) -> tuple[ProcessedMessage, list[RawJob]]:
    site = site_for(email)
    if site is None:
        return ProcessedMessage(email.message_id, "unknown", "unknown_sender"), []
    try:
        jobs = get_parser(site)(email)
    except Exception:
        logger.warning("parser %s raised on %s", site, email.message_id)
        jobs = []
    status = "parsed"
    if not jobs and extractor is not None:
        try:
            jobs = extract_with_ai(email, site, extractor)
            status = "parsed_ai"
        except Exception:
            logger.warning("AI extraction failed on %s", email.message_id)
            jobs = []
    if not jobs:
        return ProcessedMessage(email.message_id, site, "failed"), []
    return ProcessedMessage(email.message_id, site, status, jobs=len(jobs)), jobs


class GmailSource:
    name = "gmail"

    def __init__(
        self,
        address: str,
        app_password: str,
        *,
        extractor: Extractor | None = None,
        connect: Connect = default_connect,
        max_messages: int = MAX_MESSAGES,
    ) -> None:
        self.address, self._password = address, app_password
        self.extractor, self.connect, self.max_messages = extractor, connect, max_messages

    def _login(self) -> imaplib.IMAP4:
        conn = self.connect()
        try:
            conn.login(self.address, self._password)
        except imaplib.IMAP4.error as exc:
            conn.shutdown()
            raise PermissionError("Gmail login failed: check the address and app password") from exc
        return conn

    def fetch(self) -> GmailResult:
        result = GmailResult()
        conn = self._login()
        try:
            conn.select("INBOX", readonly=True)
            result.uid_validity = _uid_validity(conn)
            uids = _alert_uids(conn)[: self.max_messages]
            for uid in uids:
                _, parts = conn.uid("FETCH", uid, "(BODY.PEEK[])")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if raw is None:
                    continue
                try:
                    message, jobs = process_email(read_email(raw), self.extractor)
                except Exception:  # one unreadable email must not stop the others
                    logger.warning("could not read email uid %s", uid.decode())
                    message, jobs = ProcessedMessage(f"uid:{uid.decode()}", "unknown", "failed"), []
                message.uid = uid
                result.processed.append(message)
                result.jobs.extend(jobs)
                if message.status in ("failed", "unknown_sender"):
                    result.errors[f"gmail:{message.site}:{message.message_id}"] = message.status
        finally:
            conn.logout()
        return result

    def after_save(self, result: SourceResult) -> None:
        """Move parsed emails to Trash. Called only after the jobs were committed."""
        if not isinstance(result, GmailResult):
            raise TypeError("expected a GmailResult")
        uids = [m.uid for m in result.processed if m.uid and m.status.startswith("parsed")]
        if not uids:
            return
        conn = self._login()
        try:
            conn.select("INBOX")
            if _uid_validity(conn) != result.uid_validity:
                logger.warning("Gmail UIDVALIDITY changed; not moving emails this run")
                return
            conn.uid("MOVE", b",".join(uids), f'"{_trash_folder(conn)}"')
        finally:
            conn.logout()


def _alert_uids(conn: imaplib.IMAP4) -> list[bytes]:
    """UIDs of emails from known alert senders only, oldest first."""
    uids: set[bytes] = set()
    for expected in ALERT_SENDERS.values():
        _, data = conn.uid("SEARCH", "FROM", f'"{imap_from(expected)}"')
        uids.update(data[0].split() if data and data[0] else [])
    return sorted(uids, key=int)


def _uid_validity(conn: imaplib.IMAP4) -> bytes | None:
    _, data = conn.response("UIDVALIDITY")
    return data[0] if data and data[0] else None


def _trash_folder(conn: imaplib.IMAP4) -> str:
    """Gmail's Trash is called '[Gmail]/Trash' or '[Gmail]/Bin' depending on language."""
    _, folders = conn.list()
    for line in folders or []:
        match = TRASH_FLAG.search(line or b"")
        if match:
            return match.group(2).decode()
    return "[Gmail]/Trash"
