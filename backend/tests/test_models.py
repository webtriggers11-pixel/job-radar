from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import AppSettings, Delivery, Event, Job, JobSource


def make_job(**overrides) -> Job:
    values = {
        "fingerprint": "abc",
        "title": "Python Backend Developer",
        "company": "Example Co",
        "url": "https://example.com/job/1",
    }
    values.update(overrides)
    return Job(**values)


def test_job_defaults(session):
    job = make_job()
    session.add(job)
    session.flush()
    session.refresh(job)
    assert job.status == "new"
    assert job.description_level == "partial"
    assert job.apply_type == "job_board"
    assert job.first_seen_at.tzinfo is not None


def test_fingerprint_is_unique(session):
    session.add_all([make_job(), make_job(url="https://example.com/job/2")])
    with pytest.raises(IntegrityError):
        session.flush()


def test_unknown_status_is_rejected(session):
    session.add(make_job(status="maybe"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_job_source_unique_on_source_and_external_id(session):
    job = make_job()
    session.add(job)
    session.flush()
    session.add_all(
        [
            JobSource(job_id=job.id, source="lever", external_id="x1", url="u"),
            JobSource(job_id=job.id, source="lever", external_id="x1", url="u"),
        ]
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_one_delivery_per_job_per_day(session):
    job = make_job()
    session.add(job)
    session.flush()
    session.add_all(
        [
            Delivery(job_id=job.id, sent_on=date(2026, 1, 1)),
            Delivery(job_id=job.id, sent_on=date(2026, 1, 1)),
        ]
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_event_data_is_json(session):
    job = make_job()
    session.add(job)
    session.flush()
    session.add(Event(job_id=job.id, type="skipped", data={"reason": "location"}))
    session.flush()
    stored = session.execute(text("SELECT data->>'reason' FROM events")).scalar_one()
    assert stored == "location"


def test_settings_allows_only_one_row(session):
    session.add(AppSettings(id=1))
    session.flush()
    session.add(AppSettings(id=2))
    with pytest.raises(IntegrityError):
        session.flush()
