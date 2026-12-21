from datetime import UTC, datetime

from sqlalchemy import func, select

from app.models import Event, Job, JobSource, Run
from app.services.pipeline import collect, save_raw_job
from app.sources.base import RawJob, SourceResult


class FakeSource:
    def __init__(self, name, jobs=(), errors=None, fail=False):
        self.name, self.jobs, self.errors, self.fail = name, list(jobs), errors or {}, fail

    def fetch(self):
        if self.fail:
            raise RuntimeError("boom")
        return SourceResult(jobs=self.jobs, errors=dict(self.errors))


def raw(source="greenhouse", ext="acme:1", **kw):
    values = {
        "title": "Python Backend Engineer",
        "company": "Acme Labs",
        "url": f"https://example.test/{source}/{ext}",
        "location": "Pune, Maharashtra",
        "description": "Full description of the role.",
        "description_level": "full",
    }
    values.update(kw)
    return RawJob(source=source, external_id=ext, **values)


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def sample_sources():
    return [
        FakeSource("greenhouse", [raw(), raw(ext="acme:2", title="Django Developer")]),
        FakeSource(
            "adzuna",
            [
                raw(
                    "adzuna",
                    "99",
                    company="Acme Labs Pvt Ltd",
                    location="Pune, Maharashtra, India",
                    description="Snippet...",
                    description_level="partial",
                    apply_type="job_board",
                ),
                raw("adzuna", "100", title="Data Engineer", company="Other Co"),
            ],
        ),
    ]


def test_collect_twice_creates_no_duplicates(session):
    first = collect(session, sample_sources())
    assert count(session, Job) == 3  # greenhouse 1 and adzuna 99 are the same job
    assert count(session, JobSource) == 4
    assert first.counts["greenhouse"] == {"fetched": 2, "new": 2, "merged": 0, "seen": 0}
    assert first.counts["adzuna"] == {"fetched": 2, "new": 1, "merged": 1, "seen": 0}

    second = collect(session, sample_sources())
    assert count(session, Job) == 3
    assert count(session, JobSource) == 4
    assert second.counts["greenhouse"] == {"fetched": 2, "new": 0, "merged": 0, "seen": 2}
    assert second.counts["adzuna"] == {"fetched": 2, "new": 0, "merged": 0, "seen": 2}
    assert count(session, Run) == 2


def test_merge_keeps_full_description_and_all_sources(session):
    collect(session, sample_sources())
    job = session.scalar(select(Job).where(Job.title == "Python Backend Engineer"))
    assert job.description == "Full description of the role."
    assert job.description_level == "full"
    sources = session.scalars(select(JobSource.source).where(JobSource.job_id == job.id)).all()
    assert sorted(sources) == ["adzuna", "greenhouse"]


def test_partial_upgraded_to_full(session):
    assert (
        save_raw_job(session, raw("adzuna", "5", description="Snip", description_level="partial"))
        == "new"
    )
    job = session.scalar(select(Job))
    job.status = "scored"
    session.flush()
    assert save_raw_job(session, raw("greenhouse", "acme:5")) == "merged"
    session.refresh(job)
    assert job.description_level == "full"
    assert job.description == "Full description of the role."
    event = session.scalar(select(Event).where(Event.job_id == job.id))
    assert event.type == "description_upgraded"


def test_new_job_has_no_upgrade_event(session):
    save_raw_job(session, raw("adzuna", "5", description="Snip", description_level="partial"))
    save_raw_job(session, raw("greenhouse", "acme:5"))
    assert count(session, Event) == 0  # still `new`, so it is scored anyway


def test_merge_fills_missing_fields_and_keeps_earliest_date(session):
    early, late = datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 5, tzinfo=UTC)
    save_raw_job(session, raw("adzuna", "7", posted_at=late, salary_text=None))
    save_raw_job(session, raw("greenhouse", "acme:7", posted_at=early, salary_text="20 LPA"))
    job = session.scalar(select(Job))
    assert job.posted_at == early
    assert job.salary_text == "20 LPA"


def test_job_without_external_id_matches_by_fingerprint(session):
    assert save_raw_job(session, raw("adzuna", None)) == "new"
    assert save_raw_job(session, raw("adzuna", None)) == "merged"
    assert count(session, Job) == 1


def test_failing_source_does_not_stop_the_run(session):
    sources = [
        FakeSource("greenhouse", fail=True),
        FakeSource("lever", [raw("lever", "beta:1")], errors={"lever:gone": "HTTP 404"}),
    ]
    run = collect(session, sources)
    assert count(session, Job) == 1
    assert run.errors == {"greenhouse": "RuntimeError", "lever:gone": "HTTP 404"}
    assert run.finished_at is not None
