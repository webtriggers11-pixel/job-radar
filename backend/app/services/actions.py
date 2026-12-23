"""Every job status change goes through here. See TDD section 5.

change_status checks the transition and writes an event. Repeating the same
action has no further effect, so a double tap in Telegram is harmless.
"""

from typing import Any

from sqlalchemy.orm import Session

from app.models import Event, Job

TRANSITIONS: dict[str, frozenset[str]] = {
    "new": frozenset({"filtered_out", "scored"}),
    "filtered_out": frozenset({"new"}),  # Restore
    "scored": frozenset({"sent", "expired"}),
    "sent": frozenset({"skipped", "saved", "applied", "expired"}),
    "saved": frozenset({"applied", "expired"}),
    "applied": frozenset({"interview", "rejected"}),
    "interview": frozenset({"offer", "rejected"}),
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
