"""Daily choice, deliveries and the user's job actions. No Telegram code here.

Daily choice (TDD section 9): status `scored` or unanswered `sent`, score at or
above the minimum; order by score, then newest; take 5. Never fill up with
weak jobs.
"""

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import AppSettings, Delivery, Event, Job, Run, Score
from app.services.actions import InvalidTransition, change_status

DAILY_COUNT = 5
SKIP_REASONS = {
    "role": "wrong role",
    "exp": "experience",
    "loc": "location",
    "sal": "salary",
    "com": "company",
    "oth": "other",
}
ACTIONS = {
    "a": "applied",
    "k": "skipped",
    "s": "saved",
    # Outcomes, on the same message after Applied (STRATEGY section 8)
    "h": "hr_call",
    "i": "interview",
    "o": "offer",
    "x": "rejected",
    "n": "no_response",
}


def today(tz: str) -> date:
    return datetime.now(ZoneInfo(tz)).date()


def latest_score(session: Session, job_id: int) -> Score | None:
    return session.scalar(
        select(Score)
        .where(Score.job_id == job_id)
        .order_by(Score.created_at.desc(), Score.id.desc())
        .limit(1)
    )


# STRATEGY section 7: the daily list, in band order. Weaker jobs never fill it.
STRONG_BAND = 80  # Full >= 80 first, then Rough whose estimate is >= 80
FULL_FLOOR = 70  # then Full 70-79


def daily_band(level: str | None, total: int, estimate: int | None) -> int | None:
    """1: Full 80+, 2: Rough with estimate 80+, 3: Full 70-79, None: not sent."""
    if level == "full":
        if total >= STRONG_BAND:
            return 1
        return 3 if total >= FULL_FLOOR else None
    return 2 if max(total, estimate or 0) >= STRONG_BAND else None


def pick_daily(session: Session, min_score: int, count: int = DAILY_COUNT) -> list[Job]:
    """Up to `count` jobs: band 1, then 2, then 3 (see daily_band). Within a band the
    higher score first, then the newer posting. `min_score` stays a floor for Full jobs."""
    newest = (
        select(Score.job_id, Score.total, Score.estimate)
        .distinct(Score.job_id)
        .order_by(Score.job_id, Score.created_at.desc(), Score.id.desc())
        .subquery()
    )
    rows = session.execute(
        select(Job, newest.c.total, newest.c.estimate)
        .join(newest, newest.c.job_id == Job.id)
        .where(Job.status.in_(("scored", "sent")))
        .where((newest.c.total >= FULL_FLOOR) | (newest.c.estimate >= STRONG_BAND))
    ).all()
    picked = []
    for job, total, estimate in rows:
        band = daily_band(job.description_level, total, estimate)
        if band is None or (job.description_level == "full" and total < min_score):
            continue
        best = total if job.description_level == "full" else max(total, estimate or 0)
        posted = job.posted_at.timestamp() if job.posted_at else 0.0
        picked.append(((band, -best, -posted, -job.first_seen_at.timestamp()), job))
    picked.sort(key=lambda item: item[0])
    return [job for _, job in picked[:count]]


def record_message(session: Session, job: Job, sent_on: date, message_id: int | None) -> None:
    """Remember which Telegram message shows the job, so replies and taps find it.
    Sending again on the same day updates the message ID."""
    stmt = insert(Delivery).values(job_id=job.id, sent_on=sent_on, telegram_message_id=message_id)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[Delivery.job_id, Delivery.sent_on],
            set_={"telegram_message_id": stmt.excluded.telegram_message_id},
        )
    )
    session.flush()


def mark_sent(session: Session, job: Job, sent_on: date, message_id: int | None) -> None:
    """A daily-choice job was sent: status `sent` (no effect if already) and a delivery row."""
    change_status(session, job, "sent")
    record_message(session, job, sent_on, message_id)


def job_for_message(session: Session, message_id: int) -> Job | None:
    delivery = session.scalar(
        select(Delivery)
        .where(Delivery.telegram_message_id == message_id)
        .order_by(Delivery.sent_on.desc())
        .limit(1)
    )
    return session.get(Job, delivery.job_id) if delivery else None


def skip_reason(session: Session, job_id: int) -> str | None:
    event = session.scalar(
        select(Event)
        .where(Event.job_id == job_id, Event.type == "skip_reason")
        .order_by(Event.id.desc())
        .limit(1)
    )
    return event.data.get("reason") if event else None


# ----------------------------------------------------------------- buttons


@dataclass(frozen=True)
class Callback:
    action: str  # a, k, s or r
    job_id: int
    reason: str | None = None


def parse_callback(data: str) -> Callback | None:
    """'a:12' (any ACTIONS code) or 'r:12:loc'. Anything else is ignored."""
    parts = (data or "").split(":")
    if len(parts) not in (2, 3) or not parts[1].isdigit():
        return None
    action, job_id = parts[0], int(parts[1])
    if action in ACTIONS and len(parts) == 2:
        return Callback(action, job_id)
    if action == "r" and len(parts) == 3 and parts[2] in SKIP_REASONS:
        return Callback(action, job_id, parts[2])
    return None


@dataclass
class ActionResult:
    job: Job | None
    notice: str  # short popup text in Telegram


def apply_action(session: Session, callback: Callback) -> ActionResult:
    """Run one button tap. A repeated or late tap changes nothing and says why."""
    job = session.get(Job, callback.job_id)
    if job is None:
        return ActionResult(None, "Job not found")
    if callback.action == "r":
        return _record_skip_reason(session, job, callback.reason or "oth")
    new = ACTIONS[callback.action]
    try:
        changed = change_status(session, job, new, by="telegram")
    except InvalidTransition:
        return ActionResult(job, f"Already {job.status}")
    if not changed:
        return ActionResult(job, f"Already {new}")
    notices = {
        "applied": "Marked as applied",
        "skipped": "Skipped. Why?",
        "saved": "Saved for Sunday",
        "hr_call": "HR call: well done",
        "interview": "Interview: good luck",
        "offer": "Offer!",
        "rejected": "Marked as rejected",
        "no_response": "Marked as no response",
    }
    return ActionResult(job, notices[new])


def _record_skip_reason(session: Session, job: Job, code: str) -> ActionResult:
    if job.status != "skipped":
        return ActionResult(job, f"Already {job.status}")
    reason = SKIP_REASONS[code]
    if skip_reason(session, job.id) == reason:
        return ActionResult(job, "Reason already saved")
    session.add(Event(job_id=job.id, type="skip_reason", data={"reason": reason}))
    session.flush()
    return ActionResult(job, f"Reason saved: {reason}")


# ------------------------------------------------------------- settings


def _settings_row(session: Session) -> AppSettings:
    row = session.get(AppSettings, 1)
    if row is None:
        row = AppSettings(id=1, filters={}, schedule={}, common_answers={})
        session.add(row)
        session.flush()
    return row


def is_paused(session: Session) -> bool:
    row = session.get(AppSettings, 1)
    return bool(row and row.schedule.get("paused"))


def set_paused(session: Session, paused: bool) -> bool:
    """Returns False if it was already in that state."""
    row = _settings_row(session)
    if bool(row.schedule.get("paused")) == paused:
        return False
    row.schedule = {**row.schedule, "paused": paused}
    row.updated_at = func.now()
    session.flush()
    return True


def status_counts(session: Session) -> dict[str, int]:
    rows = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    return {status: n for status, n in rows}


def last_run(session: Session) -> Run | None:
    return session.scalar(select(Run).order_by(Run.id.desc()).limit(1))
