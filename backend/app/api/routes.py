"""Dashboard API (TDD section 11). Every route except login and session needs the
session cookie; every change also needs the X-CSRF-Token header."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.api import security
from app.config import Settings, get_settings
from app.db import get_engine
from app.llm.client import AllProvidersFailed, build_client
from app.models import JOB_STATUSES, Job
from app.profile import Candidate, Filters, ScheduleConfig, ScoringConfig, load_profile
from app.services import dashboard, delivery, schedule, scoring
from app.services import settings as app_settings
from app.sources.http import make_client

router = APIRouter(prefix="/api")
limiter = security.LoginLimiter()

SettingsDep = Annotated[Settings, Depends(get_settings)]


def db(engine: Annotated[Engine, Depends(get_engine)]) -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as session:
        yield session


DB = Annotated[Session, Depends(db)]


def _secret(settings: Settings) -> str:
    secret, hashed = settings.session_secret, settings.dashboard_password_hash
    if not (secret and secret.get_secret_value() and hashed and hashed.get_secret_value()):
        raise HTTPException(503, "Dashboard login is not set up (see README)")
    return secret.get_secret_value()


def require_user(request: Request, settings: SettingsDep) -> security.SessionInfo:
    secret = _secret(settings)
    session = security.read_session(secret, request.cookies.get(security.COOKIE))
    if session is None:
        raise HTTPException(401, "Log in first")
    if request.method not in ("GET", "HEAD", "OPTIONS") and not security.csrf_ok(
        secret, session, request.headers.get(security.CSRF_HEADER)
    ):
        raise HTTPException(403, "Missing or wrong CSRF token")
    return session


User = Annotated[security.SessionInfo, Depends(require_user)]


# -------------------------------------------------------------------- auth


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(body: LoginIn, response: Response, settings: SettingsDep) -> dict[str, Any]:
    secret = _secret(settings)
    wait = limiter.retry_after()
    if wait:
        raise HTTPException(429, "Too many failed logins. Try later.", {"Retry-After": str(wait)})
    assert settings.dashboard_password_hash is not None  # noqa: S101  (checked in _secret)
    if not security.verify_password(
        settings.dashboard_password_hash.get_secret_value(), body.password
    ):
        limiter.failed()
        raise HTTPException(401, "Wrong password")
    limiter.reset()
    token = security.new_session(secret)
    response.set_cookie(
        security.COOKIE,
        token,
        max_age=security.SESSION_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    info = security.read_session(secret, token)
    assert info is not None  # noqa: S101
    return {"ok": True, "csrf": security.csrf_token(secret, info)}


@router.post("/logout")
def logout(response: Response, user: User, settings: SettingsDep) -> dict[str, bool]:
    response.delete_cookie(security.COOKIE, path="/", secure=settings.cookie_secure, httponly=True)
    return {"ok": True}


@router.get("/session")
def session_info(request: Request, settings: SettingsDep) -> dict[str, Any]:
    secret = _secret(settings)
    info = security.read_session(secret, request.cookies.get(security.COOKIE))
    if info is None:
        return {"authenticated": False}
    return {"authenticated": True, "csrf": security.csrf_token(secret, info)}


# -------------------------------------------------------------------- jobs


def _profile(session: Session) -> Any:
    return app_settings.effective_profile(session, load_profile())


@router.get("/today")
def get_today(user: User, session: DB) -> dict[str, Any]:
    return dashboard.today(session, _profile(session).scoring.min_score)


@router.get("/jobs")
def get_jobs(
    user: User,
    session: DB,
    status: str | None = None,
    source: str | None = None,
    q: str | None = None,
    reason: str | None = None,
    page: int = 1,
) -> dict[str, Any]:
    statuses = [s for s in (status or "").split(",") if s]
    if any(s not in JOB_STATUSES for s in statuses):
        raise HTTPException(400, "Unknown status")
    return dashboard.list_jobs(
        session, statuses=statuses, source=source, query=q, reason=reason, page=page
    )


@router.get("/tracker")
def get_tracker(user: User, session: DB, settings: SettingsDep) -> dict[str, Any]:
    return dashboard.tracker(session, settings.tz)


@router.get("/rejected/reasons")
def get_reject_reasons(user: User, session: DB) -> list[dict[str, Any]]:
    return dashboard.reject_reasons(session)


def _job(session: Session, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


@router.get("/jobs/{job_id}")
def get_job(job_id: int, user: User, session: DB) -> dict[str, Any]:
    return dashboard.detail(session, _job(session, job_id))


class ActionIn(BaseModel):
    action: Literal[
        "applied", "skip", "save", "restore", "hr_call", "interview", "offer", "rejected",
        "no_response", "note", "skip_reason", "undo",
    ]  # fmt: skip
    reason: Literal["role", "exp", "loc", "sal", "com", "oth"] | None = None
    text: str | None = Field(None, max_length=dashboard.MAX_NOTE)


@router.post("/jobs/{job_id}/actions")
def post_action(job_id: int, body: ActionIn, user: User, session: DB) -> dict[str, Any]:
    job = _job(session, job_id)
    try:
        outcome = dashboard.perform(session, job, body.action, body.reason, body.text)
    except dashboard.ActionError as exc:
        session.rollback()
        raise HTTPException(409, str(exc)) from exc
    session.commit()
    return {
        "notice": outcome.notice,
        "changed": outcome.changed,
        "job": dashboard.detail(session, job),
    }


class DescriptionIn(BaseModel):
    text: str = Field(min_length=scoring.MIN_PASTED_CHARS, max_length=scoring.MAX_PASTED_CHARS)


PASTE_STATUSES = ("scored", "sent", "saved", "skipped")


@router.post("/jobs/{job_id}/description")
def post_description(
    job_id: int, body: DescriptionIn, user: User, session: DB, settings: SettingsDep
) -> dict[str, Any]:
    """The user pasted the full description: save it and score again as Full (the same
    as replying in Telegram)."""
    job = _job(session, job_id)
    if job.status not in PASTE_STATUSES:
        raise HTTPException(409, "This job can no longer be scored again")
    profile = _profile(session)
    with make_client() as http:
        client = build_client(settings, http, profile.scoring.delay_seconds)
        if client is None:
            raise HTTPException(503, "No AI provider is set up")
        try:
            result = scoring.rescore_from_text(session, job, body.text, profile, client)
        except AllProvidersFailed as exc:
            session.rollback()
            raise HTTPException(502, "Scoring failed. Try again in a few minutes.") from exc
    session.commit()
    return {
        "notice": f"New score: {result.score.total}/100 (Full description)",
        "warning": result.warning,
        "job": dashboard.detail(session, job),
    }


# ---------------------------------------------------------------- settings


class SettingsIn(BaseModel):
    candidate: Candidate
    filters: Filters
    scoring: ScoringConfig
    schedule: ScheduleConfig
    paused: bool = False


def _settings_out(session: Session) -> dict[str, Any]:
    profile = _profile(session)
    return {
        "candidate": profile.candidate.model_dump(),
        "filters": profile.filters.model_dump(),
        "scoring": profile.scoring.model_dump(),
        "schedule": profile.schedule.model_dump(),
        "paused": delivery.is_paused(session),
        "skip_reasons": delivery.SKIP_REASONS,
        # Adzuna searches every keyword in every location (STRATEGY section 5).
        "search": {
            "keywords": profile.sources.adzuna.keywords,
            "locations": profile.sources.adzuna.locations,
            "max_requests": profile.sources.adzuna.max_requests,
        },
        "sources": {
            "greenhouse": [c.slug for c in profile.sources.greenhouse],
            "lever": [c.slug for c in profile.sources.lever],
            "ashby": [c.slug for c in profile.sources.ashby],
            "workable": [c.slug for c in profile.sources.workable],
            "smartrecruiters": [c.slug for c in profile.sources.smartrecruiters],
            "adzuna": [
                s.what + (f" @ {s.where}" if s.where else "")
                for s in profile.sources.adzuna.all_searches()
            ],
        },
    }


@router.get("/settings")
def get_app_settings(user: User, session: DB) -> dict[str, Any]:
    return _settings_out(session)


@router.put("/settings")
def put_app_settings(body: SettingsIn, user: User, session: DB) -> dict[str, Any]:
    app_settings.save(
        session,
        candidate=body.candidate,
        filters=body.filters,
        scoring=body.scoring,
        schedule=body.schedule,
    )
    delivery.set_paused(session, body.paused)
    session.commit()
    return _settings_out(session)


# ------------------------------------------------------------- runs, stats


@router.get("/runs")
def get_runs(user: User, session: DB) -> list[dict[str, Any]]:
    return dashboard.runs(session)


@router.post("/run")
def post_run(user: User, session: DB) -> dict[str, Any]:
    """Run now: the worker starts it within a minute (services/schedule.py)."""
    try:
        schedule.request_run(session, datetime.now(UTC))
    except schedule.RunNowRefused as exc:
        session.rollback()
        raise HTTPException(429, str(exc)) from exc
    session.commit()
    return {
        "notice": "Run requested. It starts within a minute and takes a few minutes.",
        "run_now": schedule.run_now_state(session, datetime.now(UTC)),
    }


@router.get("/stats")
def get_stats(user: User, session: DB, settings: SettingsDep) -> dict[str, Any]:
    gmail = bool(settings.alerts_gmail_address and settings.alerts_gmail_app_password)
    return dashboard.stats(session, settings.tz, gmail_configured=gmail)
