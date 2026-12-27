import imaplib
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import Job, ProcessedEmail
from app.parsers.base import read_email
from app.services.pipeline import collect
from app.sources.gmail import GmailSource, process_email

EMAILS = Path(__file__).parent / "fixtures" / "emails"
UNKNOWN = b"From: news@example.com\r\nSubject: hi\r\nMessage-ID: <n1@example.com>\r\n\r\nhello\r\n"
# Not an alert sender, but the IMAP FROM search still matched it (forwarded, Reply-To).
JOBSPIRE = (
    b"From: Jobspire <noreply@jobspire.in>\r\nReply-To: <x@jobalert.indeed.com>\r\n"
    b"Subject: 12 new jobs for you\r\nMessage-ID: <js1@jobspire.in>\r\n\r\nhello\r\n"
)
BROKEN_INDEED = (
    b"From: Indeed <donotreply@jobalert.indeed.com>\r\nSubject: x\r\n"
    b"Message-ID: <b1@indeed.com>\r\n\r\nNew layout\r\n"
)


class FakeImap:
    """Just enough of imaplib.IMAP4 for GmailSource."""

    def __init__(self, messages, *, fail_login=False, uid_validity=b"1"):
        self.messages = messages  # {uid: bytes}
        self.fail_login, self.uid_validity = fail_login, uid_validity
        self.moved, self.selected, self.logged_out = [], [], False

    def login(self, user, password):
        if self.fail_login:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    def shutdown(self):
        pass

    def select(self, mailbox, readonly=False):
        self.selected.append((mailbox, readonly))
        return "OK", [b"3"]

    def response(self, code):
        return code, [self.uid_validity]

    def uid(self, command, *args):
        if command == "SEARCH":
            assert args[0] == "FROM"
            domain = args[1].strip('"').lstrip("@").encode()
            hits = [
                uid
                for uid, raw in self.messages.items()
                if b"@" + domain + b">" in raw.split(b"\r\n\r\n")[0].split(b"\n\n")[0]
            ]
            return "OK", [b" ".join(hits)]
        if command == "FETCH":
            return "OK", [(b"1 (BODY[] {n}", self.messages[args[0]]), b")"]
        if command == "MOVE":
            self.moved.append(args)
            return "OK", []
        raise AssertionError(command)

    def list(self):
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Bin"',
        ]

    def logout(self):
        self.logged_out = True


def source_with(fake, **kw):
    return GmailSource("alerts@example.com", "app-password", connect=lambda: fake, **kw)


def indeed_bytes(n):
    return (EMAILS / f"indeed_{n}.eml").read_bytes()


def test_fetch_parses_and_an_empty_alert_is_not_a_failure():
    fake = FakeImap({b"1": indeed_bytes(3), b"2": UNKNOWN, b"3": BROKEN_INDEED})
    result = source_with(fake).fetch()
    assert len(result.jobs) == 3
    assert [(m.site, m.status) for m in result.processed] == [
        ("indeed", "parsed"),
        ("indeed", "no_jobs"),
    ]  # the non-alert email is never downloaded
    assert result.errors == {}
    assert result.notes == {"gmail": '1 skipped: no jobs in a indeed email ("x")'}
    assert fake.selected == [("INBOX", True)]  # read-only while fetching
    assert fake.moved == [] and fake.logged_out


def test_after_save_moves_only_parsed_to_trash():
    fake = FakeImap({b"1": indeed_bytes(3), b"2": UNKNOWN, b"3": BROKEN_INDEED})
    source = source_with(fake)
    result = source.fetch()
    source.after_save(result)
    assert fake.moved == [(b"1", '"[Gmail]/Bin"')]


def test_after_save_skips_when_uid_validity_changed():
    fake = FakeImap({b"1": indeed_bytes(3)})
    source = source_with(fake)
    result = source.fetch()
    fake.uid_validity = b"2"
    source.after_save(result)
    assert fake.moved == []


def test_login_failure_is_clear_and_secret_free():
    source = source_with(FakeImap({}, fail_login=True))
    with pytest.raises(PermissionError) as info:
        source.fetch()
    assert "app-password" not in str(info.value)


def test_ai_fallback_used_when_layout_parser_finds_nothing():
    raw = (
        b"From: Indeed <donotreply@jobalert.indeed.com>\r\nSubject: x\r\n"
        b"Message-ID: <b2@indeed.com>\r\n\r\nDev at Acme\r\nhttps://in.indeed.com/viewjob?jk=1\r\n"
    )

    def fake_model(text):
        return [{"title": "Dev", "company": "Acme", "link": "[L1]"}]

    message, jobs = process_email(read_email(raw), fake_model)
    assert message.status == "parsed_ai" and len(jobs) == 1


def test_pipeline_records_emails_and_trashes_after_commit(session):
    fake = FakeImap({b"1": indeed_bytes(3), b"2": indeed_bytes(4), b"3": UNKNOWN})
    run = collect(session, [source_with(fake)])
    # 3 + 6 jobs, 2 are in both emails
    assert run.counts["gmail"] == {
        "fetched": 9,
        "new": 7,
        "merged": 0,
        "seen": 2,
        "skipped_unknown": 0,
    }
    assert len(session.scalars(select(Job)).all()) == 7
    statuses = dict(session.execute(select(ProcessedEmail.message_id, ProcessedEmail.status)).all())
    assert statuses == {
        "<fixture-3@example.test>": "parsed",
        "<fixture-4@example.test>": "parsed",
    }
    assert fake.moved == [(b"1,2", '"[Gmail]/Bin"')]

    # Same emails again (e.g. the move failed): no duplicates, rows updated.
    collect(session, [source_with(FakeImap({b"1": indeed_bytes(3), b"2": indeed_bytes(4)}))])
    assert len(session.scalars(select(Job)).all()) == 7
    assert len(session.scalars(select(ProcessedEmail)).all()) == 2


def test_nothing_is_trashed_when_saving_fails(session, monkeypatch):
    fake = FakeImap({b"1": indeed_bytes(3)})

    def broken(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr("app.services.pipeline.save_raw_jobs", broken)
    run = collect(session, [source_with(fake)])
    assert run.errors == {"gmail": "RuntimeError"}
    assert fake.moved == []


def test_bad_date_header_does_not_stop_the_fetch():
    bad_date = indeed_bytes(3).replace(
        b"Date: Mon, 21 Dec 2026 07:24:39 +0000", b"Date: not a date"
    )
    fake = FakeImap({b"1": bad_date, b"2": indeed_bytes(1)})
    result = source_with(fake).fetch()
    assert [m.status for m in result.processed] == ["parsed", "parsed"]
    assert result.jobs[0].posted_at is None  # age unknown without a date
    assert len(result.jobs) == 4


def test_unknown_sender_is_skipped_not_a_problem(caplog):
    caplog.set_level("INFO", logger="app.sources.gmail")
    result = source_with(FakeImap({b"1": JOBSPIRE})).fetch()
    assert [(m.status, m.sender) for m in result.processed] == [
        ("skipped_unknown", "noreply@jobspire.in")
    ]
    assert result.errors == {}
    assert result.notes == {
        "gmail": '1 skipped: unknown sender noreply@jobspire.in ("12 new jobs for you")'
    }
    logged = [r for r in caplog.records if "unknown sender" in r.getMessage()]
    assert logged and logged[0].levelname == "INFO"
    assert "<js1@jobspire.in>" not in result.notes["gmail"]  # no Message-ID shown


def test_skipped_email_is_counted_and_not_reported_again(session):
    run = collect(session, [source_with(FakeImap({b"1": JOBSPIRE}))])
    assert run.errors == {}
    assert run.counts["gmail"]["skipped_unknown"] == 1
    assert "noreply@jobspire.in" in run.notes["gmail"]
    status = session.get(ProcessedEmail, "<js1@jobspire.in>").status
    assert status == "skipped_unknown"

    again = collect(session, [source_with(FakeImap({b"1": JOBSPIRE}))])
    assert again.notes == {} and again.errors == {}
    assert again.counts["gmail"]["skipped_unknown"] == 0


def test_parser_exception_on_a_known_sender_is_a_problem(monkeypatch):
    def broken_parser(email):
        raise ValueError("layout changed")

    monkeypatch.setattr("app.sources.gmail.get_parser", lambda site: broken_parser)
    result = source_with(FakeImap({b"1": indeed_bytes(3)})).fetch()
    assert [m.status for m in result.processed] == ["failed"]
    assert set(result.errors) == {"gmail:indeed:<fixture-3@example.test>"}


def test_imap_login_failure_is_a_problem(session):
    run = collect(session, [source_with(FakeImap({}, fail_login=True))])
    assert set(run.errors) == {"gmail"} and run.notes == {}


def test_unreadable_email_is_marked_failed(monkeypatch):
    calls = []

    def flaky(raw):
        calls.append(1)
        if len(calls) == 1:
            raise UnicodeDecodeError("utf-8", b"", 0, 1, "bad")
        return read_email(raw)

    monkeypatch.setattr("app.sources.gmail.read_email", flaky)
    result = source_with(FakeImap({b"7": BROKEN_INDEED, b"8": indeed_bytes(1)})).fetch()
    assert [(m.message_id, m.status) for m in result.processed] == [
        ("uid:7", "failed"),
        ("<fixture-1@example.test>", "parsed"),
    ]
