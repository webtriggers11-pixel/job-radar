"""Phase 2 API: login, CSRF, job actions shared with Telegram, settings, runs and stats."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import routes, security
from app.config import Settings, get_settings
from app.db import get_engine
from app.main import app
from app.models import Event, Job, JobSource, ProcessedEmail, Run, Score
from app.profile import Profile, ScoringConfig
from app.services import delivery, schedule
from app.services import settings as app_settings
from app.services.actions import change_status

PASSWORD = "correct horse battery"
HASH = security.hash_password(PASSWORD)


@pytest.fixture
def client(migrated_engine, monkeypatch):
    settings = Settings(
        _env_file=None,  # the local .env must not leak into tests
        database_url="postgresql://unused",
        dashboard_password_hash=HASH,
        session_secret="test-secret",
        cookie_secure=False,  # TestClient talks plain http
    )
    app.dependency_overrides[get_engine] = lambda: migrated_engine
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(
        routes, "load_profile", lambda: Profile(scoring=ScoringConfig(min_score=65))
    )
    routes.limiter.reset()
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(client):
    response = client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 200
    return {security.CSRF_HEADER: response.json()["csrf"]}


def add_job(session, n, status="scored", total=80, **kw):
    job = Job(fingerprint=f"fp{n}", title=f"Python Dev {n}", company="Acme",
              url=f"https://x.test/{n}", location="Pune", **kw)  # fmt: skip
    session.add(job)
    session.flush()
    session.add(Score(job_id=job.id, total=total, skills=40, experience=20, role=15, location=5,
                      matched_skills=["Python"], missing_skills=["Kafka"], reason="ok",
                      model="t", prompt_version="t"))  # fmt: skip
    change_status(session, job, "scored")
    if status != "scored":
        job.status = status  # test setup only
    session.commit()
    return job


# -------------------------------------------------------------------- login


def test_everything_needs_login(client):
    for path in ("/api/today", "/api/jobs", "/api/jobs/1", "/api/settings", "/api/runs",
                 "/api/stats", "/api/tracker"):  # fmt: skip
        assert client.get(path).status_code == 401, path
    assert client.get("/api/session").json() == {"authenticated": False}


def test_login_sets_a_safe_cookie(client):
    response = client.post("/api/login", json={"password": PASSWORD})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert client.get("/api/session").json()["authenticated"] is True
    assert client.get("/api/stats").status_code == 200


def test_secure_flag_is_on_by_default():
    settings = Settings(_env_file=None, database_url="postgresql://unused")
    assert settings.cookie_secure is True


def test_wrong_password_and_lockout(client):
    for _ in range(security.MAX_FAILURES):
        assert client.post("/api/login", json={"password": "nope"}).status_code == 401
    locked = client.post("/api/login", json={"password": PASSWORD})
    assert locked.status_code == 429
    assert int(locked.headers["retry-after"]) > 0


def test_changes_need_the_csrf_token(client, session):
    job = add_job(session, 1, "sent")
    headers = login(client)
    url = f"/api/jobs/{job.id}/actions"
    assert client.post(url, json={"action": "applied"}).status_code == 403
    assert (
        client.post(
            url, json={"action": "applied"}, headers={security.CSRF_HEADER: "x"}
        ).status_code
        == 403
    )
    assert client.post(url, json={"action": "applied"}, headers=headers).status_code == 200


def test_logout(client):
    headers = login(client)
    assert client.post("/api/logout", headers=headers).status_code == 200
    assert client.get("/api/stats").status_code == 401


@pytest.mark.parametrize("extra", [{}, {"dashboard_password_hash": "", "session_secret": ""}])
def test_not_set_up(migrated_engine, extra):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, database_url="postgresql://unused", **extra
    )
    app.dependency_overrides[get_engine] = lambda: migrated_engine
    try:
        response = TestClient(app).post("/api/login", json={"password": "x"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503


@pytest.mark.parametrize(
    "token",
    [None, "", "garbage", "1.2.3", "9999999999.abc.0000"],
)
def test_bad_session_tokens(token):
    assert security.read_session("secret", token) is None


def test_expired_session():
    token = security.new_session("secret", now=1_000)
    assert security.read_session("secret", token, now=1_000 + 10) is not None
    assert security.read_session("secret", token, now=1_000 + security.SESSION_SECONDS + 1) is None
    assert security.read_session("other-secret", token, now=1_000) is None


# --------------------------------------------------------------- job views


def test_today_and_saved(client, session):
    best = add_job(session, 1, total=90)
    add_job(session, 2, total=40)  # too weak
    saved = add_job(session, 3, "saved")
    login(client)
    body = client.get("/api/today").json()
    assert [j["id"] for j in body["jobs"]] == [best.id]
    assert body["jobs"][0]["label"] == "Rough" and body["jobs"][0]["score"] == 90
    assert body["jobs"][0]["actions"] == ["applied", "skip", "save", "note"]
    assert [j["id"] for j in body["saved"]] == [saved.id]


def test_acting_on_a_scored_job_records_it_as_shown(client, session):
    job = add_job(session, 1, total=90)  # in Today, not sent by Telegram yet
    headers = login(client)
    assert act(client, headers, job.id, action="applied").json()["job"]["status"] == "applied"
    session.expire_all()
    events = session.scalars(select(Event).where(Event.job_id == job.id, Event.type == "status"))
    assert [e.data["to"] for e in events] == ["scored", "sent", "applied"]


def test_job_list_filters_and_pages(client, session):
    for n in range(30):
        add_job(session, n, "filtered_out" if n % 2 else "scored")
    login(client)
    first = client.get("/api/jobs").json()
    assert first["total"] == 30 and first["pages"] == 2 and len(first["items"]) == 25
    assert client.get("/api/jobs?page=2").json()["items"].__len__() == 5
    assert client.get("/api/jobs?status=filtered_out").json()["total"] == 15
    assert client.get("/api/jobs?q=dev%2012").json()["total"] == 1
    assert client.get("/api/jobs?status=bogus").status_code == 400


def test_job_detail(client, session):
    job = add_job(session, 1, "sent", description="Full text", description_level="full")
    login(client)
    body = client.get(f"/api/jobs/{job.id}").json()
    assert body["description"] == "Full text" and body["label"] == "Full"
    assert body["scores"][0]["skills"] == 40
    assert [h["data"]["to"] for h in body["history"]] == ["scored"]
    assert client.get("/api/jobs/99999").status_code == 404


# ------------------------------------------------------------------ actions


def act(client, headers, job_id, **body):
    return client.post(f"/api/jobs/{job_id}/actions", json=body, headers=headers)


def test_actions_update_the_database_and_are_safe_to_repeat(client, session):
    job = add_job(session, 1, "sent")
    headers = login(client)
    first = act(client, headers, job.id, action="save")
    assert first.json()["notice"] == "Saved for Sunday"
    again = act(client, headers, job.id, action="save")
    assert again.status_code == 200 and again.json()["changed"] is False
    assert act(client, headers, job.id, action="applied").json()["job"]["status"] == "applied"
    late = act(client, headers, job.id, action="skip")
    assert late.status_code == 409 and late.json()["detail"] == "Already applied"
    assert act(client, headers, job.id, action="interview").json()["job"]["status"] == "interview"
    assert act(client, headers, job.id, action="offer").json()["job"]["status"] == "offer"
    session.expire_all()
    events = session.scalars(select(Event).where(Event.job_id == job.id, Event.type == "status"))
    assert [e.data["to"] for e in events] == ["scored", "saved", "applied", "interview", "offer"]


def test_skip_with_reason(client, session):
    job = add_job(session, 1, "sent")
    headers = login(client)
    body = act(client, headers, job.id, action="skip", reason="loc").json()
    assert body["job"]["status"] == "skipped" and body["job"]["skip_reason"] == "location"
    assert (
        act(client, headers, job.id, action="skip_reason", reason="loc").json()["changed"] is False
    )
    assert act(client, headers, job.id, action="skip", reason="bad").status_code == 422


def test_restore_rejected_job(client, session):
    job = add_job(session, 1, "new")
    change_status(session, job, "filtered_out", reason="title_keyword", detail="has java")
    session.commit()
    headers = login(client)
    listed = client.get("/api/jobs?status=filtered_out&reason=title_keyword").json()
    assert [j["id"] for j in listed["items"]] == [job.id]
    assert client.get("/api/rejected/reasons").json() == [{"reason": "title_keyword", "count": 1}]
    body = act(client, headers, job.id, action="restore").json()
    assert body["job"]["status"] == "new" and body["job"]["reject_reason"] is None
    assert act(client, headers, job.id, action="restore").json()["changed"] is False


def test_reject_reason_groups(client, session):
    for n, reason in enumerate(["older than 10 days", "needs 5+ years", "needs 7+ years",
                                "location: Delhi", "remote not wanted", "salary below minimum"]):  # fmt: skip
        job = add_job(session, n, "new")
        change_status(session, job, "filtered_out", reason=reason)
    session.commit()
    login(client)
    groups = {g["reason"]: g["count"] for g in client.get("/api/rejected/reasons").json()}
    assert groups == {"too_old": 1, "experience": 2, "location": 2, "salary": 1}
    assert client.get("/api/jobs?status=filtered_out&reason=experience").json()["total"] == 2
    assert client.get("/api/jobs?status=filtered_out&reason=location").json()["total"] == 2


def test_notes(client, session):
    job = add_job(session, 1, "applied")
    headers = login(client)
    assert act(client, headers, job.id, action="note", text="  Called HR  ").status_code == 200
    assert act(client, headers, job.id, action="note", text=" ").status_code == 409
    notes = client.get(f"/api/jobs/{job.id}").json()["notes"]
    assert [n["text"] for n in notes] == ["Called HR"]


def test_telegram_and_dashboard_share_actions(client, session):
    job = add_job(session, 1, "sent")
    headers = login(client)
    # Telegram tap first: the dashboard sees it.
    delivery.apply_action(session, delivery.parse_callback(f"s:{job.id}"))
    session.commit()
    assert client.get(f"/api/jobs/{job.id}").json()["status"] == "saved"
    # Dashboard action next: a Telegram tap sees it and changes nothing.
    act(client, headers, job.id, action="applied")
    session.expire_all()
    result = delivery.apply_action(session, delivery.parse_callback(f"k:{job.id}"))
    assert result.notice == "Already applied"


# ------------------------------------------------------- tracker, follow-up


def test_tracker_and_follow_up(client, session):
    old = add_job(session, 1, "sent")
    change_status(session, old, "applied")
    session.commit()
    event = session.scalar(
        select(Event).where(Event.job_id == old.id, Event.data["to"].astext == "applied")
    )
    event.created_at = datetime.now(UTC) - timedelta(days=8)
    fresh = add_job(session, 2, "sent")
    change_status(session, fresh, "applied")
    add_job(session, 3, "interview")
    session.commit()
    login(client)
    tracker = client.get("/api/tracker").json()
    assert {j["id"]: j["followup_due"] for j in tracker["applied"]} == {
        old.id: True,
        fresh.id: False,
    }
    assert len(tracker["interview"]) == 1 and tracker["offer"] == []
    assert client.get("/api/stats").json()["followups_due"] == 1


def test_followups_due_only_once_and_not_after_a_change(session):
    now = datetime.now(UTC)
    job = add_job(session, 1, "sent")
    change_status(session, job, "applied")
    session.commit()
    session.scalar(select(Event).where(Event.data["to"].astext == "applied")).created_at = (
        now - timedelta(days=7, hours=1)
    )
    session.commit()
    assert [j.id for j, _ in schedule.followups_due(session, now)] == [job.id]
    schedule.mark_reminded(session, [job])
    session.commit()
    assert schedule.followups_due(session, now) == []  # reminded once
    assert len(schedule.followups_due(session, now, only_unreminded=False)) == 1
    change_status(session, job, "interview")
    session.commit()
    assert schedule.followups_due(session, now, only_unreminded=False) == []


# ----------------------------------------------------------------- settings


def test_settings_round_trip_and_apply_to_the_app(client, session):
    headers = login(client)
    current = client.get("/api/settings").json()
    assert current["scoring"]["min_score"] == 65 and current["paused"] is False
    current["candidate"]["skills"]["strong"] = ["Python", "FastAPI"]
    current["candidate"]["resume_text"] = "My resume"
    current["filters"]["locations"] = ["Pune", "Bangalore"]
    current["scoring"]["min_score"] = 70
    current["schedule"]["morning"] = "09:00"
    current["paused"] = True
    for key in ("skip_reasons", "sources"):
        current.pop(key)
    saved = client.put("/api/settings", json=current, headers=headers)
    assert saved.status_code == 200
    assert saved.json()["scoring"]["min_score"] == 70 and saved.json()["paused"] is True
    session.expire_all()
    effective = app_settings.effective_profile(session, Profile())
    assert effective.filters.locations == ["Pune", "Bangalore"]
    assert effective.candidate.skills.strong == ["Python", "FastAPI"]
    assert effective.schedule.morning == "09:00"
    assert delivery.is_paused(session)


def test_bad_settings_are_rejected(client):
    headers = login(client)
    current = client.get("/api/settings").json()
    current["scoring"]["min_score"] = 150
    assert client.put("/api/settings", json=current, headers=headers).status_code == 422
    current["scoring"]["min_score"] = 70
    current["schedule"]["morning"] = "9am"
    assert client.put("/api/settings", json=current, headers=headers).status_code == 422


def test_yaml_values_stay_until_changed(session):
    base = Profile(scoring=ScoringConfig(min_score=60))
    assert app_settings.effective_profile(session, base).scoring.min_score == 60


def test_runs_and_stats(client, session):
    session.add(Run(counts={"lever": {"fetched": 1}, "scoring": {"scored": 1}}, errors={}))
    session.commit()
    login(client)
    runs = client.get("/api/runs").json()
    assert runs[0]["complete"] is True
    stats = client.get("/api/stats").json()
    assert stats["last_run"]["id"] == runs[0]["id"] and stats["paused"] is False


def test_hash_script_updates_env_file(tmp_path, monkeypatch):
    from scripts import hash_password as script

    env = tmp_path / ".env"
    env.write_text("TZ=Asia/Kolkata\nDASHBOARD_PASSWORD_HASH=\nSESSION_SECRET=\n", encoding="utf-8")
    monkeypatch.setattr(script.getpass, "getpass", lambda prompt: PASSWORD)
    monkeypatch.setattr("sys.argv", ["hash_password", "--write", str(env)])
    assert script.main() == 0
    first = env.read_text(encoding="utf-8")
    assert first.startswith("TZ=Asia/Kolkata\n")
    hashed = first.split("DASHBOARD_PASSWORD_HASH='")[1].split("'")[0]
    assert security.verify_password(hashed, PASSWORD)
    secret = first.split("SESSION_SECRET='")[1].split("'")[0]
    assert len(secret) > 40
    assert script.main() == 0  # a second run keeps the session secret
    assert f"SESSION_SECRET='{secret}'" in env.read_text(encoding="utf-8")


def test_status_shows_the_last_gmail_run(client, session):
    login(client)
    assert client.get("/api/stats").json()["gmail"] == {
        "configured": False,
        "last_run": None,
        "sites": [],
    }
    session.add(Run(counts={"gmail": {"fetched": 3, "new": 2}, "scoring": {}},
                    errors={"gmail:indeed:<m1>": "failed"}))  # fmt: skip
    session.add(Run(counts={"lever": {"fetched": 1}}, errors={}))  # newer run without Gmail
    session.commit()
    gmail = client.get("/api/stats").json()["gmail"]["last_run"]
    assert gmail["counts"] == {"fetched": 3, "new": 2}
    assert gmail["failed_emails"] == 1 and gmail["error"] is None


def test_status_shows_gmail_per_site(client, session):
    login(client)
    session.add(Run(counts={"gmail": {"fetched": 2}, "scoring": {}}, errors={}))
    session.flush()
    session.add_all([
        ProcessedEmail(message_id="<a>", source="linkedin", status="parsed"),
        ProcessedEmail(message_id="<b>", source="hirist", status="failed"),
    ])  # fmt: skip
    job = Job(title="Backend Engineer", company="Acme", url="https://example.test/9",
              fingerprint="fp-site-9", status="new")  # fmt: skip
    session.add(job)
    session.flush()
    session.add(JobSource(job_id=job.id, source="linkedin", external_id="9", url=job.url))
    session.commit()
    sites = {s["site"]: s for s in client.get("/api/stats").json()["gmail"]["sites"]}
    assert list(sites) == ["indeed", "linkedin", "hirist", "naukri"]
    assert sites["linkedin"]["emails_last_run"] == 1 and sites["linkedin"]["jobs_last_run"] == 1
    assert sites["hirist"]["failed_waiting"] == 1
    assert sites["naukri"]["reader"] is False
