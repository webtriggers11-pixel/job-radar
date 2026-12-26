"""Every job status change goes through here. See TDD section 5.

change_status checks the transition and writes an event. Repeating the same
action has no further effect, so a double tap in Telegram is harmless.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Event, Job

TRANSITIONS: dict[str, frozenset[str]] = {
    "new": frozenset({"filtered_out", "scored"}),
    "filtered_out": frozenset({"new"}),  # Restore
    # scored/sent -> filtered_out: the recheck after new filter rules, and the AI's
    # language check on a full description (services/scoring.py)
    "scored": frozenset({"sent", "expired", "filtered_out"}),
    "sent": frozenset({"skipped", "saved", "applied", "expired", "filtered_out"}),
    "saved": frozenset({"applied", "expired"}),
    # Outcomes (STRATEGY section 8). Any step may be skipped: an HR call can come
    # straight from an interview invite, and a late reply ends No response.
    "applied": frozenset({"hr_call", "interview", "offer", "rejected", "no_response"}),
    "hr_call": frozenset({"interview", "offer", "rejected", "no_response"}),
    "interview": frozenset({"offer", "rejected", "no_response"}),
    "no_response": frozenset({"hr_call", "interview", "offer", "rejected"}),
}


class InvalidTransition(ValueError):
    def __init__(self, job_id: int, old: str, new: str) -> None:
        super().__init__(f"job {job_id}: cannot go from {old} to {new}")
        self.old, self.new = old, new


def can_change(old: str, new: str) -> bool:
    return new in TRANSITIONS.get(old, frozenset())


def change_status(session: Session, job: Job, new: str, **data: Any) -> bool:
    """Move the job to `new`. Returns False if it was already there (no event written)."""
    old = job.status
    if old == new:
        return False
    if not can_change(old, new):
        raise InvalidTransition(job.id, old, new)
    job.status = new
    if new == "filtered_out":
        job.reject_reason = str(data.get("reason") or "")[:255] or None
    elif old == "filtered_out":
        job.reject_reason = None
    session.add(Event(job_id=job.id, type="status", data={"from": old, "to": new, **data}))
    session.flush()
    return True


UNDO_SECONDS = 30  # the dashboard offers Undo for 10 seconds; this allows for slow links


class UndoNotPossible(ValueError):
    pass


def undo_last(session: Session, job: Job, by: str, now: datetime | None = None) -> str:
    """Reverse the job's last status change, if `by` made it in the last 30 seconds.

    Writes its own event (undo: true), so the history stays complete. Returns the
    status the job is back in. An undo cannot itself be undone.
    """
    now = now or datetime.now(UTC)
    last = session.scalar(
        select(Event)
        .where(Event.job_id == job.id, Event.type == "status")
        .order_by(Event.id.desc())
        .limit(1)
    )
    if (
        last is None
        or last.data.get("by") != by
        or last.data.get("undo")
        or last.data.get("to") != job.status
        or now - last.created_at > timedelta(seconds=UNDO_SECONDS)
    ):
        raise UndoNotPossible(f"job {job.id}: nothing to undo")
    old, new = last.data["from"], job.status
    job.status = old
    if old == "filtered_out":  # undo a Restore: bring back the reason it was rejected
        rejected = session.scalar(
            select(Event)
            .where(
                Event.job_id == job.id,
                Event.type == "status",
                Event.data["to"].astext == "filtered_out",
            )
            .order_by(Event.id.desc())
            .limit(1)
        )
        job.reject_reason = (rejected.data.get("reason") if rejected else None) or None
    session.add(
        Event(job_id=job.id, type="status", data={"from": new, "to": old, "by": by, "undo": True})
    )
    session.flush()
    return old
