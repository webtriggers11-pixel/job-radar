"""Weekly report and suggestions (STRATEGY section 8, TASKS 2b.6)."""

from datetime import UTC, datetime, timedelta

from app.models import Event, Job, JobSource, Score
from app.services import report
from app.services.actions import change_status

NOW = datetime(2026, 12, 27, 6, 0, tzinfo=UTC)


def add(session, n, *, title="Python Developer", source="linkedin", total=82,
        level="full", estimate=None, path=("applied",), days_ago=3):  # fmt: skip
    job = Job(fingerprint=f"r{n}", title=title, company="Acme", url=f"https://x.test/{n}",
              location="Pune", description_level=level)  # fmt: skip
    session.add(job)
    session.flush()
    session.add(JobSource(job_id=job.id, source=source, external_id=str(n), url=job.url))
    if total is not None:
        session.add(Score(job_id=job.id, total=total, estimate=estimate, skills=0, experience=0,
                          role=0, location=0, model="t", prompt_version="t"))  # fmt: skip
    change_status(session, job, "scored")
    change_status(session, job, "sent")
    for status in path:
        change_status(session, job, status)
    session.flush()
    for event in session.query(Event).filter(Event.job_id == job.id):
        event.created_at = NOW - timedelta(days=days_ago)
    session.commit()
    return job


def test_counts_by_source_title_and_score_band(session):
    add(session, 1, path=("applied", "hr_call", "interview"))
    add(session, 2, source="indeed", path=("applied", "hr_call", "rejected"))
    add(session, 3, title="Forward Deployed Engineer", total=72, days_ago=20)
    add(session, 4, title="GenAI Engineer", level="partial", total=75, estimate=84,
        path=("applied", "no_response"), days_ago=30)  # fmt: skip
    add(session, 5, path=())  # never applied: not counted
    r = report.build(session, NOW)
    assert (r.total.applications, r.total.hr_calls, r.total.interviews) == (4, 2, 1)
    assert r.total.percent == 50
    assert (r.week.applications, r.week.hr_calls) == (2, 2)
    assert r.by_source["LinkedIn"].applications == 3
    assert r.by_source["Indeed"].hr_calls == 1
    assert set(r.by_title) == {"Developer", "Forward Deployed", "AI / GenAI"}
    assert r.by_band["80+"].applications == 3  # the Rough job counts by its estimate
    assert r.by_band["70-79"].applications == 1


def test_undone_changes_do_not_count(session):
    job = add(session, 1, path=("applied", "hr_call"))
    session.add(Event(job_id=job.id, type="status",
                      data={"from": "hr_call", "to": "applied", "undo": True}))  # fmt: skip
    job.status = "applied"
    undone = add(session, 2, path=("applied",))
    session.add(Event(job_id=undone.id, type="status",
                      data={"from": "applied", "to": "scored", "undo": True}))  # fmt: skip
    undone.status = "scored"
    session.commit()
    r = report.build(session, NOW)
    assert (r.total.applications, r.total.hr_calls) == (1, 0)


def test_no_suggestions_before_15_applications(session):
    for n in range(14):
        add(session, n, source="adzuna", total=72)
    r = report.build(session, NOW)
    assert r.suggestions == []
    assert "Suggestions start after 15 applications (14 so far)" in report.text(
        r, NOW, "Asia/Kolkata"
    )


def test_suggestions_after_15_applications(session):
    for n in range(8):  # 8 Adzuna applications, no calls
        add(session, n, source="adzuna", total=72)
    for n in range(8, 13):
        add(session, n, total=85, path=("applied", "hr_call"))
    for n in range(13, 16):
        add(session, n, total=68)
    for n in range(20, 24):
        job = add(session, n, path=("skipped",))
        reason = "experience" if n < 23 else "location"
        session.add(Event(job_id=job.id, type="skip_reason", data={"reason": reason}))
    session.commit()
    r = report.build(session, NOW)
    assert r.total.applications == 16
    text = " ".join(r.suggestions)
    assert "Adzuna: no HR calls from 8 applications" in text
    assert "All 5 HR calls came from jobs scored 80+" in text
    assert "3 of your 4 skips were for experience" in text
    assert "nothing is changed" in report.text(r, NOW, "Asia/Kolkata")


def test_text_lists_groups_in_order(session):
    add(session, 1, path=("applied", "hr_call"))
    add(session, 2, total=66)
    text = report.text(report.build(session, NOW), NOW, "Asia/Kolkata")
    assert text.startswith("📊 Weekly report (21 Dec - 27 Dec)")
    assert "All applications so far: 2 applied · 1 HR call · 0 interviews · 50%" in text
    assert text.index("80+:") < text.index("65-69:")


def test_empty_report():
    r = report.Report()
    assert "No applications yet" in report.text(r, NOW, "Asia/Kolkata")
