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
    """When the job last moved to applied."""
    return session.scalar(
        select(func.max(Event.created_at)).where(
            Event.job_id == job_id, Event.type == "status", Event.data["to"].astext == "applied"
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


def mark_reminded(session: Session, jobs: list[Job]) -> None:
    for job in jobs:
        session.add(Event(job_id=job.id, type="followup_reminded", data={}))
    session.flush()
