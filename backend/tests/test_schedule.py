"""Task 1.6: schedule rules, run lock, missed-run recovery, daily messages."""

import asyncio
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.config import Settings
from app.models import Event, Job, Run, Score
from app.profile import Profile, ScheduleConfig
from app.services import delivery, schedule
from app.services.actions import change_status
from app.telegram import bot, jobs

IST = ZoneInfo("Asia/Kolkata")


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


def add_job(session, n, status="scored", total=80, **kw):
    job = Job(fingerprint=f"fp{n}", title=f"Python Dev {n}", company="Acme",
              url=f"https://x.test/{n}", **kw)  # fmt: skip
    session.add(job)
    session.flush()
    session.add(Score(job_id=job.id, total=total, skills=0, experience=0, role=0, location=0,
                      model="t", prompt_version="t"))  # fmt: skip
    change_status(session, job, "scored")
    if status != "scored":
        job.status = status  # test setup only
    session.commit()
    return job


# ------------------------------------------------------------- pure rules


def test_parse_hhmm_and_profile_validation():
    assert schedule.parse_hhmm("08:30") == time(8, 30)
    assert ScheduleConfig().nightly == "02:00"
    with pytest.raises(ValueError):
        ScheduleConfig(morning="25:00")


@pytest.mark.parametrize(
    ("now", "last", "due"),
    [
        (at(23, 8, 29), None, False),  # too early
        (at(23, 8, 30), None, True),
        (at(23, 21, 0), date(2026, 12, 22), True),  # sent yesterday: due again
        (at(23, 21, 0), date(2026, 12, 23), False),  # already sent today
    ],
)
def test_message_due(now, last, due):
    assert schedule.message_due(now, time(8, 30), last) is due


def complete_run(session, started):
    run = Run(counts={"scoring": {"scored": 1}}, errors={}, started_at=started)
    session.add(run)
    session.commit()


def test_missed_run_recovery(session):
    nightly = time(2, 0)
    assert not schedule.nightly_missed(session, at(23, 1, 0), nightly)  # before 02:00: wait
    assert schedule.nightly_missed(session, at(23, 9, 0), nightly)  # started late: run now
    complete_run(session, at(22, 2, 0))  # yesterday's run does not count
    assert schedule.nightly_missed(session, at(23, 9, 0), nightly)
    session.add(Run(counts={"lever": {}}, errors={}, started_at=at(23, 2, 0)))  # collect only
    session.commit()
    assert schedule.nightly_missed(session, at(23, 9, 0), nightly)
    complete_run(session, at(23, 2, 1))
    assert not schedule.nightly_missed(session, at(23, 9, 0), nightly)  # today's run complete


def test_once_a_day_markers(session):
    assert schedule.last_sent(session, "morning") is None
    schedule.mark_sent_today(session, "morning", date(2026, 12, 23))
    schedule.mark_sent_today(session, "evening", date(2026, 12, 22))
    session.commit()
    assert schedule.last_sent(session, "morning") == date(2026, 12, 23)
    assert schedule.last_sent(session, "evening") == date(2026, 12, 22)
    delivery.set_paused(session, True)  # other schedule keys are kept
    session.commit()
    assert schedule.last_sent(session, "morning") == date(2026, 12, 23)


def test_expire_old_jobs(session):
    now = datetime(2026, 12, 23, tzinfo=UTC)
    old = now - timedelta(days=11)
    expiring = [add_job(session, n, status, posted_at=old) for n, status in
                enumerate(["scored", "sent", "saved"])]  # fmt: skip
    kept = [
        add_job(session, 10, "applied", posted_at=old),  # final action: kept
        add_job(session, 11, "skipped", posted_at=old),
        add_job(session, 12, "sent", posted_at=now - timedelta(days=3)),  # still fresh
    ]
    assert schedule.expire_old_jobs(session, 10, now) == 3
    session.commit()
    assert {j.status for j in expiring} == {"expired"}
    assert [j.status for j in kept] == ["applied", "skipped", "sent"]
    assert schedule.expire_old_jobs(session, 10, now) == 0  # safe to run again


def test_unanswered_and_saved_lists(session):
    day = date(2026, 12, 23)
    waiting = add_job(session, 1)
    acted = add_job(session, 2)
    delivery.mark_sent(session, waiting, day, 1)
    delivery.mark_sent(session, acted, day, 2)
    change_status(session, acted, "applied")
    saved = add_job(session, 3, "saved")
    session.commit()
    assert [j.id for j in schedule.unanswered_today(session, day)] == [waiting.id]
    assert schedule.unanswered_today(session, date(2026, 12, 24)) == []
    assert [j.id for j in schedule.saved_jobs(session)] == [saved.id]


def test_record_message_keeps_saved_status(session):
    job = add_job(session, 1, "saved")
    delivery.record_message(session, job, date(2026, 12, 27), 900)
    session.commit()
    assert job.status == "saved"
    assert delivery.job_for_message(session, 900).id == job.id


def test_run_lock_allows_one_run(migrated_engine):
    with schedule.run_lock(migrated_engine) as first:
        assert first is True
        with schedule.run_lock(migrated_engine) as second:
            assert second is False
    with schedule.run_lock(migrated_engine) as again:
        assert again is True  # released


# --------------------------------------------------------------- jobs


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text, kw.get("reply_markup")))
        return SimpleNamespace(message_id=1000 + len(self.sent))


def make_deps(engine, run_job=None):
    settings = Settings(database_url="postgresql://unused", telegram_chat_id=42, tz="Asia/Kolkata")
    return bot.BotDeps(
        settings, Profile(), engine, http=None,
        run_job=run_job or (lambda: None),
    )  # fmt: skip


def run_job(job, deps, fake_now=None, monkeypatch=None):
    fake = FakeBot()
    context = SimpleNamespace(bot=fake, application=SimpleNamespace(bot_data={"deps": deps}))
    if fake_now is not None:
        monkeypatch.setattr(schedule, "local_now", lambda tz: fake_now)
    asyncio.run(job(context))
    return fake.sent


def test_morning_sends_once(session, migrated_engine, monkeypatch):
    add_job(session, 1, total=90)
    deps = make_deps(migrated_engine)
    first = run_job(jobs.morning, deps, at(23, 8, 30), monkeypatch)
    assert len(first) == 1 and "Python Dev 1" in first[0][1]
    assert run_job(jobs.morning, deps, at(23, 9, 0), monkeypatch) == []  # restart: not again
    session.expire_all()
    assert schedule.last_sent(session, "morning") == date(2026, 12, 23)


def test_morning_with_no_jobs_says_so(migrated_engine, monkeypatch):
    sent = run_job(jobs.morning, make_deps(migrated_engine), at(23, 8, 30), monkeypatch)
    assert sent[0][1].startswith("No new jobs")


def test_morning_skipped_when_today_already_sent_by_command(session, migrated_engine, monkeypatch):
    job = add_job(session, 1, total=90)
    delivery.mark_sent(session, job, date(2026, 12, 23), 5)
    session.commit()
    assert run_job(jobs.morning, make_deps(migrated_engine), at(23, 8, 30), monkeypatch) == []


def test_paused_sends_nothing(session, migrated_engine, monkeypatch):
    add_job(session, 1, total=90)
    delivery.set_paused(session, True)
    session.commit()
    deps = make_deps(migrated_engine, run_job=lambda: pytest.fail("must not run"))
    for job in (jobs.morning, jobs.evening, jobs.nightly):
        assert run_job(job, deps, at(23, 22, 0), monkeypatch) == []


def test_evening_reminder_only_for_unanswered(session, migrated_engine, monkeypatch):
    waiting = add_job(session, 1)
    delivery.mark_sent(session, waiting, date(2026, 12, 23), 1)
    session.commit()
    deps = make_deps(migrated_engine)
    sent = run_job(jobs.evening, deps, at(23, 21, 0), monkeypatch)
    assert "1 of today's jobs have no action" in sent[0][1]
    assert run_job(jobs.evening, deps, at(23, 21, 30), monkeypatch) == []  # once a day


def test_no_evening_reminder_when_everything_has_an_action(session, migrated_engine, monkeypatch):
    job = add_job(session, 1)
    delivery.mark_sent(session, job, date(2026, 12, 23), 1)
    change_status(session, job, "skipped")
    session.commit()
    assert run_job(jobs.evening, make_deps(migrated_engine), at(23, 21, 0), monkeypatch) == []


def test_sunday_list(session, migrated_engine, monkeypatch):
    saved = add_job(session, 1, "saved")
    deps = make_deps(migrated_engine)
    assert run_job(jobs.sunday, deps, at(26, 11, 0), monkeypatch) == []  # Saturday
    sent = run_job(jobs.sunday, deps, at(27, 11, 0), monkeypatch)
    assert sent[0][1].startswith("📊 Weekly report")  # the weekly report comes first
    assert sent[1][1] == "Sunday list: 1 saved jobs."
    assert "Python Dev 1" in sent[2][1] and sent[2][2] is not None  # with buttons
    session.expire_all()
    assert delivery.job_for_message(session, 1003).id == saved.id  # replies and taps work
    assert run_job(jobs.sunday, deps, at(27, 12, 0), monkeypatch) == []


def test_sunday_report_is_sent_without_saved_jobs(migrated_engine, monkeypatch):
    sent = run_job(jobs.sunday, make_deps(migrated_engine), at(27, 11, 0), monkeypatch)
    assert len(sent) == 1 and "No applications yet" in sent[0][1]


def test_nightly_reports_problems(migrated_engine, monkeypatch):
    run = Run(id=3, counts={"lever": {"fetched": 1, "new": 1}}, errors={"gmail": "login failed"})
    deps = make_deps(migrated_engine, run_job=lambda: (run, None))
    sent = run_job(jobs.nightly, deps, at(23, 2, 0), monkeypatch)
    assert "problems" in sent[0][1] and "gmail: login failed" in sent[0][1]


def test_nightly_crash_is_reported(migrated_engine, monkeypatch):
    def boom():
        raise ConnectionError("db down")

    sent = run_job(jobs.nightly, make_deps(migrated_engine, run_job=boom), at(23, 2), monkeypatch)
    assert sent[0][1] == "⚠️ Nightly run failed: ConnectionError"


def test_quiet_nightly_sends_nothing(migrated_engine, monkeypatch):
    run = Run(id=3, counts={"lever": {}}, errors={})
    deps = make_deps(migrated_engine, run_job=lambda: (run, None))
    assert run_job(jobs.nightly, deps, at(23, 2, 0), monkeypatch) == []


def test_startup_runs_a_missed_nightly_then_due_messages(session, migrated_engine, monkeypatch):
    add_job(session, 1, total=90)
    calls = []

    def fake_run():
        calls.append("run")
        return Run(id=1, counts={}, errors={}), None

    deps = make_deps(migrated_engine, run_job=fake_run)
    sent = run_job(jobs.startup, deps, at(23, 9, 0), monkeypatch)
    assert calls == ["run"]
    assert len(sent) == 1  # morning jobs; evening and Sunday not due yet


def test_event_history_untouched_by_markers(session):
    schedule.mark_sent_today(session, "morning", date(2026, 12, 23))
    session.commit()
    assert session.scalars(select(Event)).all() == []


# ------------------------------------------------------- follow-ups, Phase 2


def applied_days_ago(session, n, days, now):
    job = add_job(session, n, "sent")
    change_status(session, job, "applied")
    session.flush()
    event = session.scalar(
        select(Event).where(Event.job_id == job.id, Event.data["to"].astext == "applied")
    )
    event.created_at = now - timedelta(days=days)
    session.commit()
    return job


def test_morning_sends_follow_up_once(session, migrated_engine, monkeypatch):
    now = at(23, 8, 30)
    applied_days_ago(session, 1, 8, now)
    applied_days_ago(session, 2, 3, now)  # too recent
    deps = make_deps(migrated_engine)
    sent = run_job(jobs.morning, deps, now, monkeypatch)
    assert sent[0][1].startswith("No new jobs")
    assert "Follow up: 1 applications" in sent[1][1] and "Python Dev 1" in sent[1][1]
    assert "Python Dev 2" not in sent[1][1]
    later = run_job(jobs.morning, deps, at(24, 8, 30), monkeypatch)
    assert all("Follow up" not in text for _, text, _ in later)  # once per application


def test_follow_up_also_sent_when_today_was_sent_by_command(session, migrated_engine, monkeypatch):
    now = at(23, 8, 30)
    applied_days_ago(session, 1, 10, now)
    job = add_job(session, 2, total=90)
    delivery.mark_sent(session, job, date(2026, 12, 23), 5)
    session.commit()
    sent = run_job(jobs.morning, make_deps(migrated_engine), now, monkeypatch)
    assert len(sent) == 1 and sent[0][1].startswith("Follow up")


def test_bot_uses_dashboard_settings(session, migrated_engine):
    from app.profile import Candidate, Filters, ScoringConfig
    from app.services import settings as app_settings

    deps = make_deps(migrated_engine)
    assert deps.profile.scoring.min_score == 65
    app_settings.save(session, candidate=Candidate(), filters=Filters(),
                      scoring=ScoringConfig(min_score=72), schedule=ScheduleConfig(morning="09:15"))  # fmt: skip
    session.commit()
    assert deps.profile.scoring.min_score == 65  # cached for a short time
    deps._cached = None
    assert deps.profile.scoring.min_score == 72
    assert deps.profile.schedule.morning == "09:15"


class FakeJob:
    def __init__(self, name):
        self.name, self.removed = name, False

    def schedule_removal(self):
        self.removed = True


class FakeQueue:
    def __init__(self):
        self.jobs = []

    def run_daily(self, callback, when, days=None, name=None):
        self.jobs.append((FakeJob(name), when))

    def get_jobs_by_name(self, name):
        return [j for j, _ in self.jobs if j.name == name and not j.removed]


def test_reschedule_when_times_change(session, migrated_engine):
    from app.profile import Candidate, Filters, ScoringConfig
    from app.services import settings as app_settings

    deps = make_deps(migrated_engine)
    application = SimpleNamespace(bot_data={"deps": deps}, job_queue=FakeQueue())
    jobs.schedule_daily(application, jobs._times(deps))
    assert len(application.job_queue.jobs) == 4
    context = SimpleNamespace(application=application)
    asyncio.run(jobs.reschedule(context))
    assert len(application.job_queue.jobs) == 4  # nothing changed
    app_settings.save(session, candidate=Candidate(), filters=Filters(), scoring=ScoringConfig(),
                      schedule=ScheduleConfig(morning="09:15"))  # fmt: skip
    session.commit()
    deps._cached = None
    asyncio.run(jobs.reschedule(context))
    live = [(j.name, when) for j, when in application.job_queue.jobs if not j.removed]
    assert len(live) == 4
    assert dict(live)["morning"].hour == 9 and dict(live)["morning"].minute == 15


# ------------------------------------------------------------- run now


def test_run_now_request_once_and_ten_minute_gap(session):
    now = datetime.now(UTC)
    session.add(Run(started_at=now - timedelta(minutes=4), counts={}, errors={}))
    session.flush()
    with pytest.raises(schedule.RunNowRefused) as refused:
        schedule.request_run(session, now)  # the last run started 4 minutes ago
    assert refused.value.allowed_at == now - timedelta(minutes=4) + schedule.RUN_NOW_GAP
    later = now + timedelta(minutes=7)
    schedule.request_run(session, later)
    state = schedule.run_now_state(session, later)
    assert state["requested_at"] is not None and state["next_allowed_at"] is not None
    with pytest.raises(schedule.RunNowRefused, match="already waiting"):
        schedule.request_run(session, later + timedelta(minutes=20))
    assert schedule.take_run_request(session) is not None
    assert schedule.take_run_request(session) is None  # taken once
    assert schedule.run_now_state(session, later)["requested_at"] is None


def test_worker_runs_a_requested_run_even_when_paused(session, migrated_engine):
    ran = []
    run = Run(id=5, counts={"lever": {"fetched": 1}}, errors={})
    deps = make_deps(migrated_engine, run_job=lambda: ran.append(1) or (run, None))
    assert run_job(jobs.run_now, deps) == [] and ran == []  # nothing requested
    delivery.set_paused(session, True)
    schedule.request_run(session, datetime.now(UTC))
    session.commit()
    assert run_job(jobs.run_now, deps) == []  # quiet when all went well
    assert ran == [1]
    assert run_job(jobs.run_now, deps) == [] and ran == [1]  # the request was used up


def test_notes_alone_do_not_make_a_run_have_problems(session, migrated_engine):
    run = Run(id=9, counts={"gmail": {"fetched": 0, "skipped_unknown": 1}}, errors={},
              notes={"gmail": "1 skipped: unknown sender noreply@jobspire.in",
                     "adzuna": "stopped at 50 requests (max_requests)"})  # fmt: skip
    deps = make_deps(migrated_engine, run_job=lambda: (run, None))
    schedule.request_run(session, datetime.now(UTC))
    session.commit()
    assert run_job(jobs.run_now, deps) == []  # quiet: nothing failed


def test_scoring_failure_makes_a_run_have_problems(session, migrated_engine):
    run = Run(id=10, counts={}, errors={"scoring": "all AI providers rate limited"})
    deps = make_deps(migrated_engine, run_job=lambda: (run, None))
    schedule.request_run(session, datetime.now(UTC))
    session.commit()
    [(_, text, _)] = run_job(jobs.run_now, deps)
    assert "Run had problems" in text and "rate limited" in text


def test_requested_run_reports_problems(session, migrated_engine):
    run = Run(id=6, counts={}, errors={"adzuna": "HTTP 500"})
    deps = make_deps(migrated_engine, run_job=lambda: (run, None))
    schedule.request_run(session, datetime.now(UTC))
    session.commit()
    [(_, text, _)] = run_job(jobs.run_now, deps)
    assert "Run had problems" in text and "adzuna: HTTP 500" in text
