"""Schedule rules (TDD section 14). No Telegram code here.

- One nightly run at a time: a PostgreSQL advisory lock.
- If the server was off at the nightly time, run when it starts, unless today's
  run is complete.
- Each daily message (morning, evening, Sunday) is sent at most once per day.
- Jobs with no final action expire after the maximum job age.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from app.models import AppSettings, Delivery, Event, Job, Run
from app.services.actions import change_status

RUN_LOCK_KEY = 482_117_301  # any fixed number; only this app uses it
EXPIRING = ("scored", "sent", "saved")


@contextmanager
def run_lock(engine: Engine) -> Iterator[bool]:
    """Yields True if this process got the lock. Released when the block ends,
    and by PostgreSQL if the process dies."""
    with engine.connect() as conn:
        got = bool(
            conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": RUN_LOCK_KEY}).scalar()
        )
        conn.commit()  # session-level lock: no transaction is held open during the run
        try:
            yield got
        finally:
            if got:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": RUN_LOCK_KEY})
                conn.commit()


def local_now(tz: str) -> datetime:
    return datetime.now(ZoneInfo(tz))


def parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def scheduled_today(now: datetime, at: time) -> datetime:
    """Today's scheduled moment in the same time zone as `now`."""
    return datetime.combine(now.date(), at, tzinfo=now.tzinfo)


def run_complete_since(session: Session, since: datetime) -> bool:
    """A run that collected and scored (counts has 'scoring') started after `since`."""
    runs = session.scalars(select(Run).where(Run.started_at >= since.astimezone(UTC)))
    return any("scoring" in run.counts for run in runs)


def nightly_missed(session: Session, now: datetime, at: time) -> bool:
    """True if today's nightly time has passed and no complete run happened since."""
    due = scheduled_today(now, at)
    return now >= due and not run_complete_since(session, due)


def message_due(now: datetime, at: time, last_sent: date | None) -> bool:
    """A daily message is due once its time has passed, if not sent today yet."""
    return now >= scheduled_today(now, at) and last_sent != now.date()


# --------------------------------------------------- once-a-day markers


def _settings(session: Session) -> AppSettings:
    row = session.get(AppSettings, 1)
    if row is None:
        row = AppSettings(id=1, filters={}, schedule={}, common_answers={})
        session.add(row)
        session.flush()
    return row


def last_sent(session: Session, key: str) -> date | None:
    row = session.get(AppSettings, 1)
    value = row.schedule.get(f"last_{key}") if row else None
    return date.fromisoformat(value) if value else None


def mark_sent_today(session: Session, key: str, day: date) -> None:
    row = _settings(session)
    row.schedule = {**row.schedule, f"last_{key}": day.isoformat()}
    row.updated_at = func.now()
    session.flush()


# ------------------------------------------------------------- run now
# The dashboard asks for a run; the worker picks the request up within a minute
# (telegram/jobs.py). At most one run per RUN_NOW_GAP, counting the nightly run.

RUN_NOW_GAP = timedelta(minutes=10)
RUN_REQUEST = "run_requested_at"


class RunNowRefused(ValueError):
    def __init__(self, message: str, allowed_at: datetime | None = None) -> None:
        super().__init__(message)
        self.allowed_at = allowed_at


def _requested(row: AppSettings | None) -> datetime | None:
    value = row.schedule.get(RUN_REQUEST) if row else None
    return datetime.fromisoformat(value) if value else None


def run_now_state(session: Session, now: datetime) -> dict[str, str | None]:
    """For the Status page: a waiting request, and when the next one is allowed."""
    requested = _requested(session.get(AppSettings, 1))
    last_start = session.scalar(select(func.max(Run.started_at)))
    latest = max((t for t in (requested, last_start) if t is not None), default=None)
    allowed = latest + RUN_NOW_GAP if latest is not None else None
    return {
        "requested_at": requested.isoformat() if requested else None,
        "next_allowed_at": allowed.isoformat() if allowed and allowed > now else None,
    }


def request_run(session: Session, now: datetime) -> datetime:
    """Store a run request. Refused while one waits or within RUN_NOW_GAP of the last run."""
    row = _settings(session)
    if _requested(row) is not None:
        raise RunNowRefused("A run is already waiting to start.")
    state = run_now_state(session, now)
    if state["next_allowed_at"]:
        allowed = datetime.fromisoformat(state["next_allowed_at"])
        raise RunNowRefused("A run started less than 10 minutes ago.", allowed)
    row.schedule = {**row.schedule, RUN_REQUEST: now.astimezone(UTC).isoformat()}
    row.updated_at = func.now()
    session.flush()
    return now


def take_run_request(session: Session) -> datetime | None:
    """The worker's side: return and clear a waiting request (row locked, so only once)."""
    row = session.get(AppSettings, 1, with_for_update=True)
    requested = _requested(row)
    if row is not None and requested is not None:
        row.schedule = {k: v for k, v in row.schedule.items() if k != RUN_REQUEST}
        row.updated_at = func.now()
        session.flush()
    return requested


# ----------------------------------------------------------- job lists


def expire_old_jobs(session: Session, max_age_days: int, now: datetime) -> int:
    """scored, sent and saved jobs older than the maximum age become expired."""
    cutoff = now.astimezone(UTC) - timedelta(days=max_age_days)
    age = func.coalesce(Job.posted_at, Job.first_seen_at)
    jobs = session.scalars(select(Job).where(Job.status.in_(EXPIRING), age < cutoff)).all()
    for job in jobs:
        change_status(session, job, "expired", by="schedule")
    return len(jobs)


def unanswered_today(session: Session, day: date) -> list[Job]:
    """Jobs delivered today that still have no action."""
    return list(
        session.scalars(
            select(Job)
            .join(Delivery, Delivery.job_id == Job.id)
            .where(Delivery.sent_on == day, Job.status == "sent")
            .order_by(Job.id)
        )
    )


def saved_jobs(session: Session) -> list[Job]:
    return list(session.scalars(select(Job).where(Job.status == "saved").order_by(Job.id)))


# ------------------------------------------------------------ follow-ups

FOLLOW_UP_DAYS = 7


def applied_at(session: Session, job_id: int) -> datetime | None:
    """When the job last moved to applied. An Undo back to applied does not count."""
    return session.scalar(
        select(func.max(Event.created_at)).where(
            Event.job_id == job_id,
            Event.type == "status",
            Event.data["to"].astext == "applied",
            Event.data["undo"].astext.is_(None),
        )
    )


def followups_due(
    session: Session, now: datetime, days: int = FOLLOW_UP_DAYS, only_unreminded: bool = True
) -> list[tuple[Job, datetime]]:
    """Applied jobs with no status change for `days` days (oldest first)."""
    cutoff = now.astimezone(UTC) - timedelta(days=days)
    reminded = select(Event.job_id).where(Event.type == "followup_reminded")
    query = select(Job).where(Job.status == "applied")
    if only_unreminded:
        query = query.where(Job.id.not_in(reminded))
    due = []
    for job in session.scalars(query):
        at = applied_at(session, job.id)
        if at is not None and at <= cutoff:
            due.append((job, at))
    return sorted(due, key=lambda item: item[1])


NO_RESPONSE_DAYS = 21


def mark_no_response(session: Session, now: datetime, days: int = NO_RESPONSE_DAYS) -> int:
    """Applied jobs with no reply for `days` days move to no_response (STRATEGY section 8).

    Only `applied`: an HR call or interview already is a reply. Returns how many moved.
    """
    cutoff = now.astimezone(UTC) - timedelta(days=days)
    moved = 0
    for job in session.scalars(select(Job).where(Job.status == "applied")):
        at = applied_at(session, job.id)
        if at is not None and at <= cutoff:
            change_status(
                session, job, "no_response", by="schedule", reason=f"no reply in {days} days"
            )
            moved += 1
    return moved


def mark_reminded(session: Session, jobs: list[Job]) -> None:
    for job in jobs:
        session.add(Event(job_id=job.id, type="followup_reminded", data={}))
    session.flush()
