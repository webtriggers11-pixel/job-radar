"""Task 1.5: every button updates the database, double taps are safe, only the owner is served."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.config import Settings
from app.llm.client import AllProvidersFailed
from app.llm.schemas import ScoreOutput
from app.models import Delivery, Event, Job, Run, Score
from app.profile import Candidate, Profile, ScoringConfig, Skills
from app.services import delivery
from app.services.actions import change_status
from app.telegram import bot, messages

DAY = date(2026, 12, 23)
PROFILE = Profile(
    candidate=Candidate(skills=Skills(strong=["Python", "FastAPI"])),
    scoring=ScoringConfig(min_score=65, delay_seconds=0),
)
REPLY = ScoreOutput(
    mandatory_skills=["Python"],
    preferred_skills=[],
    role=10,
    primary_language="Python",
    risks=[],
    reason="Fit.",
)
LONG_TEXT = "We build Python and FastAPI services. Needs 2+ years of experience. " * 5


def add_job(session, n, total=None, status="new", **kw):
    values = {
        "fingerprint": f"fp{n}",
        "title": f"Python Developer {n}",
        "company": "Acme <Labs>",
        "url": f"https://example.test/{n}",
        "location": "Pune",
        "description": "snippet",
        "description_level": "partial",
        "posted_at": datetime(2026, 12, 20, tzinfo=UTC) + timedelta(hours=n),
    }
    values.update(kw)
    job = Job(**values)
    session.add(job)
    session.flush()
    if total is not None:
        session.add(
            Score(job_id=job.id, total=total, skills=0, experience=0, role=0, location=0,
                  matched_skills=["Python"], missing_skills=["Kafka"], reason="ok",
                  model="test", prompt_version="t")
        )  # fmt: skip
        session.flush()
        change_status(session, job, "scored")
    if status not in ("new", "scored"):
        job.status = status  # test setup only
    session.commit()
    return job


def count(session, model, *where):
    return session.scalar(select(func.count()).select_from(model).where(*where))


# ------------------------------------------------------------ daily choice


def _full(session, n, total, **kw):
    return add_job(session, n, total, description_level="full", **kw)


def _rough(session, n, total, estimate=None):
    job = add_job(session, n, total)
    delivery.latest_score(session, job.id).estimate = estimate
    session.commit()
    return job


@pytest.mark.parametrize(
    ("level", "total", "estimate", "band"),
    [
        ("full", 92, None, 1),
        ("full", 80, None, 1),
        ("partial", 75, 84, 2),  # Rough, capped at 75, estimate 84
        ("partial", 80, None, 2),  # older score with no estimate: the total counts
        ("full", 79, None, 3),
        ("full", 70, None, 3),
        ("full", 69, None, None),
        ("partial", 75, 79, None),  # Rough below 80 is never sent
        ("partial", 72, None, None),
    ],
)
def test_daily_bands(level, total, estimate, band):
    assert delivery.daily_band(level, total, estimate) == band


def test_pick_daily_goes_band_by_band_and_never_fills_with_weaker_jobs(session):
    full_70 = _full(session, 1, 70)
    rough_84 = _rough(session, 2, 75, estimate=84)
    full_95 = _full(session, 3, 95)
    full_77 = _full(session, 4, 77)
    rough_90 = _rough(session, 5, 75, estimate=90)
    full_81 = _full(session, 6, 81)
    _rough(session, 7, 75, estimate=78)  # Rough under 80: never
    _full(session, 8, 66)  # Full under 70: never
    _full(session, 9, 99, status="applied")  # already acted on
    picked = [j.id for j in delivery.pick_daily(session, 65)]
    assert picked == [full_95.id, full_81.id, rough_90.id, rough_84.id, full_77.id]
    assert full_70.id not in picked  # the 6th: the list holds 5


def test_pick_daily_shorter_list_when_few_jobs_qualify(session):
    only = _full(session, 1, 72)
    _rough(session, 2, 75, estimate=70)
    assert [j.id for j in delivery.pick_daily(session, 65)] == [only.id]


def test_min_score_stays_a_floor_for_full_jobs(session):
    _full(session, 1, 72)
    assert delivery.pick_daily(session, 75) == []


def test_pick_daily_uses_the_newest_score(session):
    job = add_job(session, 1, 40)
    session.add(Score(job_id=job.id, total=88, skills=0, experience=0, role=0, location=0,
                      model="t", prompt_version="t"))  # fmt: skip
    session.commit()
    assert [j.id for j in delivery.pick_daily(session, 65)] == [job.id]


def test_pick_daily_ties_go_to_the_newest_job(session):
    old = add_job(session, 1, 80)
    new = add_job(session, 2, 80)
    assert [j.id for j in delivery.pick_daily(session, 65)] == [new.id, old.id]


def test_pick_daily_full_80_comes_before_rough_with_a_higher_estimate(session):
    rough = _rough(session, 1, 75, estimate=95)  # newer, higher estimate, but Rough
    full = _full(session, 0, 80)
    assert [j.id for j in delivery.pick_daily(session, 65)] == [full.id, rough.id]


def test_no_jobs(session):
    add_job(session, 1, 50)
    assert delivery.pick_daily(session, 65) == []
    assert "65" in messages.no_jobs_text(65)


def test_mark_sent_is_safe_to_repeat(session):
    job = add_job(session, 1, 80)
    delivery.mark_sent(session, job, DAY, 111)
    delivery.mark_sent(session, job, DAY, 222)  # /today again the same day
    session.commit()
    assert job.status == "sent"
    assert count(session, Delivery) == 1
    assert delivery.job_for_message(session, 222).id == job.id
    assert delivery.job_for_message(session, 111) is None
    assert count(session, Event, Event.data["to"].astext == "sent") == 1
    assert [j.id for j in delivery.pick_daily(session, 65)] == [job.id]  # unanswered: eligible


# ----------------------------------------------------------------- buttons


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("a:12", delivery.Callback("a", 12)),
        ("k:12", delivery.Callback("k", 12)),
        ("s:12", delivery.Callback("s", 12)),
        ("r:12:loc", delivery.Callback("r", 12, "loc")),
        ("r:12", None),
        ("r:12:bad", None),
        ("x:12", delivery.Callback("x", 12)),
        ("z:12", None),
        ("a:12:loc", None),
        ("a:abc", None),
        ("", None),
    ],
)
def test_parse_callback(data, expected):
    assert delivery.parse_callback(data) == expected


def tap(session, data):
    result = delivery.apply_action(session, delivery.parse_callback(data))
    session.commit()
    return result.notice


def test_applied_button(session):
    job = add_job(session, 1, 80, status="sent")
    assert tap(session, f"a:{job.id}") == "Marked as applied"
    assert job.status == "applied"
    assert tap(session, f"a:{job.id}") == "Already applied"  # double tap
    assert count(session, Event, Event.job_id == job.id, Event.data["to"].astext == "applied") == 1


def test_save_then_applied(session):
    job = add_job(session, 1, 80, status="sent")
    assert tap(session, f"s:{job.id}") == "Saved for Sunday"
    assert tap(session, f"s:{job.id}") == "Already saved"
    assert job.status == "saved"
    assert tap(session, f"a:{job.id}") == "Marked as applied"
    assert job.status == "applied"


def test_skip_then_reason(session):
    job = add_job(session, 1, 80, status="sent")
    assert tap(session, f"k:{job.id}") == "Skipped. Why?"
    assert job.status == "skipped"
    assert tap(session, f"r:{job.id}:loc") == "Reason saved: location"
    assert tap(session, f"r:{job.id}:loc") == "Reason already saved"  # double tap
    assert tap(session, f"r:{job.id}:sal") == "Reason saved: salary"  # changed mind
    assert delivery.skip_reason(session, job.id) == "salary"
    assert count(session, Event, Event.type == "skip_reason") == 2


def test_late_taps_change_nothing(session):
    job = add_job(session, 1, 80, status="sent")
    tap(session, f"a:{job.id}")
    assert tap(session, f"k:{job.id}") == "Already applied"
    assert tap(session, f"s:{job.id}") == "Already applied"
    assert tap(session, f"r:{job.id}:loc") == "Already applied"
    assert job.status == "applied"


def test_unknown_job(session):
    assert tap(session, "a:99999") == "Job not found"


# ---------------------------------------------------------------- messages


def test_job_text_escapes_and_labels(session):
    job = add_job(session, 1, 80, status="sent", title="<b>Dev</b> & Co", salary_text="₹8 LPA")
    score = delivery.latest_score(session, job.id)
    text = messages.job_text(job, score)
    assert "&lt;b&gt;Dev&lt;/b&gt; &amp; Co" in text
    assert "Acme &lt;Labs&gt;, Pune, years unknown" in text
    assert "<b>80/100</b> (Rough)" in text
    assert "Reply with the full description" in text
    assert (
        text.splitlines()[1] == "🔎 <b>Possible match - paste full description for real score</b>"
    )
    assert "Missing: Kafka" in text and "Salary: ₹8 LPA" in text
    job.description_level = "full"
    assert "(Full)" in messages.job_text(job, score)
    assert "Reply with" not in messages.job_text(job, score)
    assert "Possible match" not in messages.job_text(job, score)


def test_job_text_shows_all_seven_items(session):
    """STRATEGY section 5 / TASKS 2b.4."""
    job = add_job(session, 1, 72, status="sent", min_exp=2, max_exp=4,
                  url="https://example.test/job?a=1&b=2", apply_type="company_site")  # fmt: skip
    score = delivery.latest_score(session, job.id)
    score.technical, score.screening, score.estimate = 42, 30, 72
    score.reason = "Built Django REST APIs for a SaaS product."
    score.details = {
        "parts": {},
        "mandatory": {"matched": ["Python", "Django"], "missing": ["AWS"]},
        "preferred": {"matched": [], "missing": ["Kafka"]},
        "risks": ["asks 3+ years", "AWS required"],
    }
    text = messages.job_text(job, score, sources=["linkedin"], tz="Asia/Kolkata")
    assert "Must-have: has Python, Django; missing AWS" in text  # 1
    assert "Nice to have: has none; missing Kafka" in text  # 2
    assert "Risks: asks 3+ years, AWS required" in text  # 3
    assert "Pune, 2-4 years" in text and "Posted 20 Dec · Company site" in text  # 4
    assert "<b>Technical 42/60 · Screening 30/40</b>" in text  # 5
    assert "Why apply: Built Django REST APIs for a SaaS product." in text  # 6
    assert '<a href="https://example.test/job?a=1&amp;b=2">Open the original posting</a>' in text
    assert "· Check first" in text  # verdict in plain words


def test_job_text_unknowns_and_routes(session):
    job = add_job(session, 1, 70, status="sent", posted_at=None, url="javascript:alert(1)")
    text = messages.job_text(job, delivery.latest_score(session, job.id), sources=["linkedin"])
    assert "Posting date unknown · Quick apply on LinkedIn" in text
    assert "Risks: none known" in text
    assert "<a href" not in text  # only http(s) links
    assert "Match:" not in text  # older scores: AI skill lists are not shown as matched


def test_capped_rough_score_shows_the_estimate(session):
    job = add_job(session, 1, 75, status="sent")
    score = delivery.latest_score(session, job.id)
    score.skills, score.experience, score.role, score.location = 50, 10, 20, 10
    assert "<b>75 (est. 90)/100</b> (Rough)" in messages.job_text(job, score)  # score-v3
    score.estimate = 88  # score-v4 stores the estimate
    assert "<b>75 (est. 88)/100</b> (Rough)" in messages.job_text(job, score)
    score.estimate, score.total = 70, 70  # not capped, so no estimate
    assert "<b>70/100</b> (Rough)" in messages.job_text(job, score)


def test_unknown_values_are_shown_as_unknown(session):
    job = add_job(session, 1, 80, status="sent", location=None)
    text = messages.job_text(job, delivery.latest_score(session, job.id))
    assert "location unknown" in text and "years unknown" in text


def flat(keyboard):
    return [(b.text, b.callback or b.url) for row in keyboard for b in row]


def test_keyboards_follow_the_status(session):
    job = add_job(session, 1, 80, status="sent")
    i = job.id
    assert flat(messages.job_keyboard(job)) == [
        ("Open job", "https://example.test/1"), ("Applied", f"a:{i}"),
        ("Skip", f"k:{i}"), ("Save for Sunday", f"s:{i}"),
    ]  # fmt: skip
    job.status = "saved"
    assert flat(messages.job_keyboard(job)) == [
        ("Open job", "https://example.test/1"), ("Applied", f"a:{i}")
    ]  # fmt: skip
    job.status = "skipped"
    reasons = flat(messages.job_keyboard(job))
    assert [d for _, d in reasons][:6] == [f"r:{i}:{c}" for c in delivery.SKIP_REASONS]
    assert flat(messages.job_keyboard(job, "location")) == [("Open job", "https://example.test/1")]
    job.status = "applied"
    assert flat(messages.job_keyboard(job)) == [
        ("HR call", f"h:{i}"), ("Interview", f"i:{i}"), ("Rejected", f"x:{i}"),
        ("No response", f"n:{i}"), ("Open job", "https://example.test/1"),
    ]  # fmt: skip
    job.status = "offer"
    assert flat(messages.job_keyboard(job)) == [("Open job", "https://example.test/1")]


def test_callback_data_fits_telegram_limit(session):
    job = add_job(session, 1, 80, status="skipped")
    job.id = 2_147_483_647
    for row in messages.job_keyboard(job):
        for button in row:
            assert button.url or len(button.callback.encode()) <= 64


def test_bad_link_gets_no_open_button(session):
    job = add_job(session, 1, 80, status="sent", url="javascript:alert(1)")
    assert "Open job" not in [t for t, _ in flat(messages.job_keyboard(job))]


def test_run_summary_reports_failures():
    run = Run(id=7, counts={"lever": {"fetched": 3, "new": 1}}, errors={"gmail": "login failed"})
    text = messages.run_summary(run, scored=2, stopped="all AI providers rate limited")
    assert "lever: 3 found, 1 new" in text
    assert "gmail: login failed" in text and "rate limited" in text


def test_run_summary_shows_skipped_emails_on_the_source_line():
    run = Run(id=8, errors={},
              counts={"gmail": {"fetched": 0, "new": 0, "skipped_unknown": 1}},
              notes={"gmail": '1 skipped: unknown sender noreply@jobspire.in ("12 new jobs")'})  # fmt: skip
    text = messages.run_summary(run)
    assert (
        'gmail: 0 found, 0 new (1 skipped: unknown sender noreply@jobspire.in ("12 new jobs"))'
        in messages.html.unescape(text)
    )
    assert "⚠️" not in text


# ------------------------------------------------------------ bot handlers


@pytest.fixture
def deps(migrated_engine):
    settings = Settings(database_url="postgresql://unused", telegram_chat_id=42, tz="Asia/Kolkata")
    return bot.BotDeps(settings, PROFILE, migrated_engine, http=None, run_job=lambda: "done")


class FakeClient:
    def __init__(self, reply):
        self.reply = reply

    def generate(self, system, user, schema, cls):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply, "groq:test"


def test_only_the_owner_is_served():
    def update(chat_id):
        return SimpleNamespace(effective_chat=SimpleNamespace(id=chat_id) if chat_id else None)

    assert bot.is_owner(update(42), 42)
    assert not bot.is_owner(update(43), 42)
    assert not bot.is_owner(update(None), 42)
    assert not bot.is_owner(update(42), 0)  # no chat ID configured: serve nobody


def test_button_from_a_stranger_is_ignored(deps):
    called = []
    query = SimpleNamespace(data="a:1", answer=lambda *a: called.append(a))
    update = SimpleNamespace(callback_query=query, effective_chat=SimpleNamespace(id=999))
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"deps": deps}))
    asyncio.run(bot.on_button(update, context))
    assert called == []


def test_handle_button_updates_db_and_renders(session, deps):
    job = add_job(session, 1, 80, status="sent")
    notice, text, keyboard = bot.handle_button(deps, f"a:{job.id}")
    assert notice == "Marked as applied"
    assert "✅ Applied" in text
    assert [d for _, d in flat(keyboard)][:4] == [f"{c}:{job.id}" for c in "hixn"]
    again = bot.handle_button(deps, f"a:{job.id}")
    assert again[0] == "Already applied" and again[1] == text  # same message: safe
    session.expire_all()
    assert session.get(Job, job.id).status == "applied"


def test_send_today_records_deliveries(session, deps):
    a = add_job(session, 1, 90)
    add_job(session, 2, 40)
    prepared = bot.prepare_today(deps)
    assert [job_id for job_id, _, _ in prepared] == [a.id]
    bot.record_sent(deps, [(a.id, 555)])
    session.expire_all()
    assert session.get(Job, a.id).status == "sent"
    assert delivery.job_for_message(session, 555).id == a.id


def test_reply_with_full_description_scores_again(session, deps, monkeypatch):
    job = add_job(session, 1, 70)
    delivery.mark_sent(session, job, DAY, 777)
    session.commit()
    monkeypatch.setattr(bot, "build_client", lambda *a: FakeClient(REPLY))

    answer, text, _ = bot.handle_reply(deps, 777, LONG_TEXT)

    new = delivery.latest_score(session, job.id)
    assert new.total > 70 and new.technical is not None
    assert answer.startswith(f"New score: {new.total}/100 (Full).")
    assert "(Full)" in text
    session.expire_all()
    job = session.get(Job, job.id)
    assert job.description_level == "full"
    assert job.min_exp == 2
    assert job.status == "sent"
    assert count(session, Score, Score.job_id == job.id) == 2  # the old score is kept


def test_reply_warns_when_the_full_text_fails_a_rule(session, deps, monkeypatch):
    job = add_job(session, 1, 70)
    delivery.mark_sent(session, job, DAY, 777)
    session.commit()
    monkeypatch.setattr(bot, "build_client", lambda *a: FakeClient(REPLY))
    answer, _, _ = bot.handle_reply(deps, 777, "We need 8+ years of experience in Python. " * 6)
    assert "needs 8+ years" in answer


def test_short_or_stray_replies_change_nothing(session, deps, monkeypatch):
    job = add_job(session, 1, 70)
    delivery.mark_sent(session, job, DAY, 777)
    session.commit()
    monkeypatch.setattr(bot, "build_client", lambda *a: FakeClient(REPLY))
    assert "more than 200 characters" in bot.handle_reply(deps, 777, "too short")[0]
    assert "not a job" in bot.handle_reply(deps, 123, LONG_TEXT)[0]
    assert count(session, Score) == 1


def test_reply_when_ai_fails_saves_nothing(session, deps, monkeypatch):
    job = add_job(session, 1, 70)
    delivery.mark_sent(session, job, DAY, 777)
    session.commit()
    failure = AllProvidersFailed({"groq": "timeout"}, rate_limited=False)
    monkeypatch.setattr(bot, "build_client", lambda *a: FakeClient(failure))
    assert "Could not score" in bot.handle_reply(deps, 777, LONG_TEXT)[0]
    session.expire_all()
    assert session.get(Job, job.id).description_level == "partial"
    assert count(session, Score) == 1


def test_pause_and_resume_are_safe_to_repeat(session, deps):
    assert bot.handle_pause(deps, True).startswith("Paused")
    assert bot.handle_pause(deps, True) == "Already paused."
    session.expire_all()
    assert delivery.is_paused(session)
    assert bot.handle_pause(deps, False) == "Resumed."
    assert bot.handle_pause(deps, False) == "Already running."


def test_status(session, deps):
    add_job(session, 1, 80)
    session.add(Run(counts={}, errors={"gmail": "x"}))
    session.commit()
    text = bot.handle_status(deps)
    assert "Running normally" in text and "1 errors" in text and "scored 1" in text


def test_run_command_refuses_a_second_run(deps):
    sent = []

    async def fake_send(update, text, keyboard=None):
        sent.append(text)

    async def scenario():
        await deps.run_lock.acquire()  # a run is going
        context = SimpleNamespace(application=SimpleNamespace(bot_data={"deps": deps}))
        await bot.cmd_run(SimpleNamespace(), context)

    original = bot.send
    bot.send = fake_send
    try:
        asyncio.run(scenario())
    finally:
        bot.send = original
    assert sent == ["A run is already going."]


def test_outcome_buttons_after_applied(session):
    """STRATEGY 8: Applied -> HR call -> Interview -> Offer, set from Telegram."""
    job = add_job(session, 1, 80, status="sent")
    assert tap(session, f"a:{job.id}") == "Marked as applied"
    assert tap(session, f"h:{job.id}") == "HR call: well done"
    assert tap(session, f"h:{job.id}") == "Already hr_call"  # double tap
    assert tap(session, f"i:{job.id}") == "Interview: good luck"
    assert tap(session, f"o:{job.id}") == "Offer!"
    assert job.status == "offer"
    assert tap(session, f"x:{job.id}") == "Already offer"  # an offer is final
    assert "🎉 Offer" in messages.job_text(job, None)
