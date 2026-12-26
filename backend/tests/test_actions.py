import pytest
from sqlalchemy import select

from app.models import JOB_STATUSES, Event, Job
from app.services.actions import TRANSITIONS, InvalidTransition, can_change, change_status


def make_job(session, status="new"):
    n = session.info["n"] = session.info.get("n", 0) + 1
    job = Job(fingerprint=f"fp-{n}", title="Dev", company="Acme", url="https://x.test")
    session.add(job)
    session.flush()
    job.status = status  # test setup only
    session.flush()
    return job


def events(session, job):
    return list(session.scalars(select(Event).where(Event.job_id == job.id).order_by(Event.id)))


ALLOWED = [(old, new) for old, targets in TRANSITIONS.items() for new in sorted(targets)]
BLOCKED = [
    (old, new)
    for old in JOB_STATUSES
    for new in JOB_STATUSES
    if old != new and new not in TRANSITIONS.get(old, frozenset())
]


def test_transitions_follow_the_tdd():
    assert TRANSITIONS["new"] == {"filtered_out", "scored"}
    assert TRANSITIONS["filtered_out"] == {"new"}
    assert TRANSITIONS["sent"] == {"skipped", "saved", "applied", "expired", "filtered_out"}
    for targets in TRANSITIONS.values():
        assert targets <= set(JOB_STATUSES)


def test_every_allowed_change_writes_an_event(session):
    for old, new in ALLOWED:  # one database session for all of them, to keep it fast
        job = make_job(session, old)
        assert change_status(session, job, new, by="test") is True, (old, new)
        assert job.status == new
        [event] = events(session, job)
        assert event.type == "status"
        assert event.data == {"from": old, "to": new, "by": "test"}


@pytest.mark.parametrize(("old", "new"), BLOCKED)
def test_blocked_change(old, new):
    assert can_change(old, new) is False


def test_blocked_change_raises_and_changes_nothing(session):
    job = make_job(session, "new")
    with pytest.raises(InvalidTransition):
        change_status(session, job, "applied")
    assert job.status == "new"
    assert events(session, job) == []


def test_double_tap_has_no_further_effect(session):
    job = make_job(session, "sent")
    assert change_status(session, job, "applied") is True
    assert change_status(session, job, "applied") is False
    assert len(events(session, job)) == 1


def test_filter_reason_is_stored_and_cleared_on_restore(session):
    job = make_job(session, "new")
    change_status(session, job, "filtered_out", reason="location: Chennai")
    assert job.reject_reason == "location: Chennai"
    change_status(session, job, "new")
    assert job.reject_reason is None
    assert [e.data["to"] for e in events(session, job)] == ["filtered_out", "new"]
