"""Data and actions for the dashboard (Phase 2). No HTTP code here.

Every status change goes through services/actions.py, the same as Telegram, so
an action in one shows in the other.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Delivery, Event, Job, JobSource, ProcessedEmail, Run, Score
from app.parsers.base import ALERT_SENDERS, SITES_WITHOUT_READER
from app.services import delivery, present, schedule
from app.services.actions import (
    TRANSITIONS,
    InvalidTransition,
    UndoNotPossible,
    change_status,
    undo_last,
)

PAGE_SIZE = 25
TRACKER_STATUSES = ("applied", "hr_call", "interview", "offer", "rejected", "no_response")
FOLLOW_UP_STATUSES = ("applied", "hr_call", "interview")  # still waiting on the company
REPLIED = ("hr_call", "interview", "offer")
MAX_NOTE = 2000

# Dashboard action -> target status. "note" and "skip_reason" change no status.
ACTION_TARGETS = {
    "applied": "applied",
    "hr_call": "hr_call",
    "no_response": "no_response",
    "skip": "skipped",
    "save": "saved",
    "restore": "new",
    "interview": "interview",
    "offer": "offer",
    "rejected": "rejected",
}


# Rejected page groups -> reject_reason patterns written by services/rules.py.
REASON_GROUPS = {
    "too_old": ("older than %",),
    "experience": ("needs %",),
    "blocked_company": ("blocked company%",),
    "title_keyword": ("title_keyword%",),
    "location": ("location%", "remote not wanted%"),
    "salary": ("salary%",),
    "scam": ("scam%",),
    "product_specialist": ("product specialist%",),
    "wrong_language": ("wrong primary language%",),
    "senior_title": ("senior title%",),
    "already_applied": ("already applied%",),
}


def reason_group(reason: str | None) -> str:
    text = (reason or "").lower()
    for group, patterns in REASON_GROUPS.items():
        if any(text.startswith(p.rstrip("%")) for p in patterns):
            return group
    return "other"


class ActionError(ValueError):
    pass


# UI.md section 2: the words the user sees.
PLAIN_STATUS = {
    "new": "New",
    "scored": "New",
    "sent": "New",
    "saved": "Saved for later",
    "skipped": "Skipped",
    "applied": "Applied",
    "hr_call": "HR call",
    "interview": "Interview",
    "offer": "Offer",
    "rejected": "Rejected",
    "no_response": "No response",
    "expired": "Expired",
    "filtered_out": "Not a match",
}


SHOWN_FIRST = ("applied", "skipped", "saved")  # a scored job seen in Today counts as sent


def allowed_actions(status: str) -> list[str]:
    targets = TRANSITIONS.get("sent" if status == "scored" else status, frozenset())
    actions = [a for a, target in ACTION_TARGETS.items() if target in targets]
    if status == "filtered_out":
        actions = ["restore"]
    if status == "skipped":
        actions.append("skip_reason")
    return [*actions, "note"]


def years_text(job: Job) -> str | None:
    if job.min_exp is not None and job.max_exp is not None:
        return f"{job.min_exp}-{job.max_exp} years"
    if job.min_exp is not None:
        return f"{job.min_exp}+ years"
    return None


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value else None


def _sources(session: Session, job_ids: list[int]) -> dict[int, list[str]]:
    rows = session.execute(
        select(JobSource.job_id, JobSource.source).where(JobSource.job_id.in_(job_ids))
    ).all()
    out: dict[int, list[str]] = {}
    for job_id, source in rows:
        out.setdefault(job_id, [])
        if source not in out[job_id]:
            out[job_id].append(source)
    return out


def _latest_scores(session: Session, job_ids: list[int]) -> dict[int, Score]:
    rows = session.scalars(
        select(Score)
        .where(Score.job_id.in_(job_ids))
        .distinct(Score.job_id)
        .order_by(Score.job_id, Score.created_at.desc(), Score.id.desc())
    )
    return {score.job_id: score for score in rows}


def summaries(session: Session, jobs: list[Job], now: datetime | None = None) -> list[dict]:
    ids = [job.id for job in jobs]
    scores = _latest_scores(session, ids)
    sources = _sources(session, ids)
    due = {job.id for job, _ in _due(session, now)}
    out = []
    for job in jobs:
        score = scores.get(job.id)
        out.append(
            {
                "id": job.id,
                "title": job.title,
                "company": job.company,
                "location": job.location,
                "years": years_text(job),
                "salary": job.salary_text,
                "url": job.url,
                "status": job.status,
                "reject_reason": job.reject_reason,
                "description_level": job.description_level,
                "label": "Full" if job.description_level == "full" else "Rough",
                "apply_type": job.apply_type,
                "posted_at": _iso(job.posted_at),
                "first_seen_at": _iso(job.first_seen_at),
                "sources": sources.get(job.id, []),
                "apply_route": present.apply_route(job.apply_type, sources.get(job.id, [])),
                "min_exp": job.min_exp,
                "verdict": present.verdict(job.description_level, score),
                "score": score.total if score else None,
                **present.card_score(score),
                "matched_skills": score.matched_skills if score else [],
                "missing_skills": score.missing_skills if score else [],
                "reason": score.reason if score else None,
                "followup_due": job.id in due,
                "actions": allowed_actions(job.status),
            }
        )
    return out


def _due(session: Session, now: datetime | None) -> list[tuple[Job, datetime]]:
    return schedule.followups_due(session, now or datetime.now(UTC), only_unreminded=False)


# ------------------------------------------------------------------ lists


def list_jobs(
    session: Session,
    *,
    statuses: list[str] | None = None,
    source: str | None = None,
    query: str | None = None,
    reason: str | None = None,
    page: int = 1,
) -> dict[str, Any]:
    stmt = select(Job)
    if statuses:
        stmt = stmt.where(Job.status.in_(statuses))
    if source:
        stmt = stmt.where(Job.id.in_(select(JobSource.job_id).where(JobSource.source == source)))
    if query:
        like = f"%{query.strip()}%"
        stmt = stmt.where(or_(Job.title.ilike(like), Job.company.ilike(like)))
    if reason == "other":  # everything no group pattern matches
        known = [p for patterns in REASON_GROUPS.values() for p in patterns]
        stmt = stmt.where(
            or_(Job.reject_reason.is_(None), ~or_(*(Job.reject_reason.ilike(p) for p in known)))
        )
    elif reason:
        patterns = REASON_GROUPS.get(reason, (f"{reason}%",))
        stmt = stmt.where(or_(*(Job.reject_reason.ilike(p) for p in patterns)))
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page = max(page, 1)
    jobs = list(
        session.scalars(
            stmt.order_by(Job.first_seen_at.desc(), Job.id.desc())
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
    )
    return {
        "items": summaries(session, jobs),
        "total": total,
        "page": page,
        "pages": max(1, -(-total // PAGE_SIZE)),
    }


VERDICTS = ("strong", "check", "weak")


def today(session: Session, min_score: int) -> dict[str, Any]:
    jobs = summaries(session, delivery.pick_daily(session, min_score))
    last = runs(session, 1)
    return {
        "jobs": jobs,
        "saved": summaries(session, schedule.saved_jobs(session)),
        "min_score": min_score,
        "counts": {v: sum(j["verdict"] == v for j in jobs) for v in VERDICTS},
        "last_run": last[0] if last else None,
    }


def _last_change(session: Session, job_ids: list[int]) -> dict[int, datetime]:
    """Time of each job's last status change that still stands.

    An undo and the change it reversed cancel out, so Undo does not restart the
    follow-up clock.
    """
    kept: dict[int, list[datetime]] = {}
    events = session.scalars(
        select(Event)
        .where(Event.job_id.in_(job_ids), Event.type == "status")
        .order_by(Event.created_at, Event.id)
    )
    for event in events:
        times = kept.setdefault(event.job_id, [])
        if event.data.get("undo"):
            if times:
                times.pop()
        else:
            times.append(event.created_at)
    return {job_id: times[-1] for job_id, times in kept.items() if times}


def tracker(session: Session, tz: str, now: datetime | None = None) -> dict[str, Any]:
    """Applications by status, newest first, and this month's response rate (UI.md 7).

    follow_up: still waiting on the company and no change for FOLLOW_UP_DAYS.
    """
    now = now or datetime.now(UTC)
    jobs = list(session.scalars(select(Job).where(Job.status.in_(TRACKER_STATUSES))))
    items = summaries(session, jobs, now)
    changed = _last_change(session, [j.id for j in jobs])
    wait = now - timedelta(days=schedule.FOLLOW_UP_DAYS)
    for item in items:
        applied = schedule.applied_at(session, item["id"])
        last = changed.get(item["id"])
        item["applied_at"] = _iso(applied)
        item["changed_at"] = _iso(last)
        # max(0, ...): the database clock can be a little ahead of this one
        item["days_since_applied"] = max(0, (now - applied).days) if applied else None
        item["follow_up"] = bool(
            item["status"] in FOLLOW_UP_STATUSES and last is not None and last <= wait
        )
    items.sort(key=lambda i: i["applied_at"] or "", reverse=True)
    return {
        "columns": {s: [i for i in items if i["status"] == s] for s in TRACKER_STATUSES},
        "rate": response_rate(session, tz, now),
    }


def response_rate(session: Session, tz: str, now: datetime | None = None) -> dict[str, Any]:
    """Applications this month (local time) and how many got a reply.

    A reply is an HR call, interview or offer, including ones later rejected.
    Undone changes do not count: an undone Applied is back in the Today list.
    """
    now = now or datetime.now(UTC)
    local = now.astimezone(ZoneInfo(tz))
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    applied_ids = select(Event.job_id).where(
        Event.type == "status",
        Event.data["to"].astext == "applied",
        Event.data["undo"].astext.is_(None),
        Event.created_at >= start,
    )
    jobs = list(
        session.scalars(
            select(Job).where(Job.id.in_(applied_ids), Job.status.in_(TRACKER_STATUSES))
        )
    )
    # Moves into a reply status, less the undone ones (an undo event goes *from* it).
    net: dict[int, int] = {}
    for event in session.scalars(
        select(Event).where(Event.job_id.in_([j.id for j in jobs]), Event.type == "status")
    ):
        if event.data.get("undo"):
            net[event.job_id] = net.get(event.job_id, 0) - (event.data.get("from") in REPLIED)
        else:
            net[event.job_id] = net.get(event.job_id, 0) + (event.data.get("to") in REPLIED)
    reached = {job_id for job_id, n in net.items() if n > 0}
    replies = sum(1 for j in jobs if j.status in REPLIED or j.id in reached)
    applications = len(jobs)
    return {
        "month": local.strftime("%B"),
        "applications": applications,
        "replies": replies,
        "percent": round(100 * replies / applications) if applications else 0,
    }


def reject_reasons(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(
        select(Job.reject_reason, func.count())
        .where(Job.status == "filtered_out")
        .group_by(Job.reject_reason)
        .order_by(func.count().desc())
    ).all()
    groups: dict[str, int] = {}
    for reason, n in rows:
        key = reason_group(reason)
        groups[key] = groups.get(key, 0) + n
    return [{"reason": k, "count": v} for k, v in sorted(groups.items(), key=lambda i: -i[1])]


# ----------------------------------------------------------------- details


def detail(session: Session, job: Job) -> dict[str, Any]:
    [summary] = summaries(session, [job])
    scores = list(
        session.scalars(
            select(Score)
            .where(Score.job_id == job.id)
            .order_by(Score.created_at.desc(), Score.id.desc())
        )
    )
    events = list(
        session.scalars(
            select(Event).where(Event.job_id == job.id).order_by(Event.created_at, Event.id)
        )
    )
    sources = session.scalars(select(JobSource).where(JobSource.job_id == job.id)).all()
    sent = session.scalars(select(Delivery.sent_on).where(Delivery.job_id == job.id)).all()
    return {
        **summary,
        "description": job.description,
        "skip_reason": delivery.skip_reason(session, job.id),
        "scores": [
            {
                "total": s.total,
                "skills": s.skills,
                "experience": s.experience,
                "role": s.role,
                "location": s.location,
                "matched_skills": s.matched_skills,
                "missing_skills": s.missing_skills,
                "reason": s.reason,
                "technical": s.technical,
                "screening": s.screening,
                "estimate": s.estimate,
                "details": s.details,
                "model": s.model,
                "prompt_version": s.prompt_version,
                "created_at": _iso(s.created_at),
            }
            for s in scores
        ],
        "history": [
            {"type": e.type, "data": e.data, "created_at": _iso(e.created_at)}
            for e in events
            if e.type != "note"
        ],
        "notes": [
            {"text": e.data.get("text", ""), "created_at": _iso(e.created_at)}
            for e in events
            if e.type == "note"
        ],
        "source_links": [
            {"source": s.source, "url": s.url, "seen_at": _iso(s.seen_at)} for s in sources
        ],
        "sent_on": [d.isoformat() for d in sorted(sent)],
    }


# ----------------------------------------------------------------- actions


@dataclass
class ActionOutcome:
    notice: str
    changed: bool


def perform(
    session: Session, job: Job, action: str, reason: str | None = None, text: str | None = None
) -> ActionOutcome:
    """Run one dashboard action. Repeating it has no further effect."""
    if action == "note":
        body = (text or "").strip()
        if not body:
            raise ActionError("A note needs text")
        session.add(Event(job_id=job.id, type="note", data={"text": body[:MAX_NOTE]}))
        session.flush()
        return ActionOutcome("Note saved", True)
    if action == "undo":
        try:
            back = undo_last(session, job, by="dashboard")
        except UndoNotPossible as exc:
            raise ActionError("Too late to undo") from exc
        return ActionOutcome(f"Undone: back to {PLAIN_STATUS.get(back, back)}", True)
    if action == "skip_reason" or (action == "skip" and job.status == "skipped" and reason):
        return _skip_reason(session, job, reason)
    if action not in ACTION_TARGETS:
        raise ActionError(f"Unknown action: {action}")
    target = ACTION_TARGETS[action]
    try:
        if job.status == "scored" and target in SHOWN_FIRST:
            change_status(session, job, "sent", by="dashboard")
        changed = change_status(session, job, target, by="dashboard")
    except InvalidTransition as exc:
        raise ActionError(f"Already {job.status}") from exc
    if not changed:
        return ActionOutcome(f"Already {job.status}", False)
    if action == "skip" and reason:
        _skip_reason(session, job, reason)
    notices = {
        "applied": "Marked as applied",
        "skip": "Skipped",
        "save": "Saved for Sunday",
        "restore": "Restored. It will be scored in the next run.",
        "hr_call": "Moved to HR call",
        "interview": "Moved to Interview",
        "offer": "Moved to Offer",
        "rejected": "Moved to Rejected",
        "no_response": "Moved to No response",
    }
    return ActionOutcome(notices[action], True)


def _skip_reason(session: Session, job: Job, code: str | None) -> ActionOutcome:
    if job.status != "skipped":
        raise ActionError(f"Already {job.status}")
    if code not in delivery.SKIP_REASONS:
        raise ActionError("Unknown skip reason")
    reason = delivery.SKIP_REASONS[code]
    if delivery.skip_reason(session, job.id) == reason:
        return ActionOutcome("Reason already saved", False)
    session.add(Event(job_id=job.id, type="skip_reason", data={"reason": reason}))
    session.flush()
    return ActionOutcome(f"Reason saved: {reason}", True)


# ------------------------------------------------------------ runs, stats


def runs(session: Session, limit: int = 20) -> list[dict[str, Any]]:
    rows = session.scalars(select(Run).order_by(Run.id.desc()).limit(limit))
    return [
        {
            "id": r.id,
            "started_at": _iso(r.started_at),
            "finished_at": _iso(r.finished_at),
            "counts": r.counts,
            "errors": r.errors,
            "complete": "scoring" in r.counts,
        }
        for r in rows
    ]


SOURCE_ORDER = ("gmail", "adzuna", "greenhouse", "lever", "ashby", "workable", "smartrecruiters")
STALE_AFTER = timedelta(hours=36)  # a daily source not seen for this long is amber
RUNS_FOR_STATUS = 30


def source_status(session: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    """One row per source from its latest run, then AI scoring (UI.md 10).

    state: red when that run had an error, amber when stopped early or not run for
    36 hours, else green.
    """
    now = now or datetime.now(UTC)
    recent = list(session.scalars(select(Run).order_by(Run.id.desc()).limit(RUNS_FOR_STATUS)))
    seen = {k for r in recent for k in [*r.counts, *r.errors]} - {"scoring"}
    names = [n for n in SOURCE_ORDER if n in seen] + sorted(seen - set(SOURCE_ORDER))
    rows = []
    for name in [*names, "scoring"]:
        run = next((r for r in recent if name in r.counts or name in r.errors), None)
        if run is None:
            continue
        counts, error = run.counts.get(name, {}), run.errors.get(name)
        note = (run.notes or {}).get(name)
        if error and not str(error).startswith("stopped at"):  # older runs kept limits here
            state = "red"
        elif (
            error
            or (note and str(note).startswith("stopped at"))
            or now - run.started_at > STALE_AFTER
        ):
            state = "amber"
        else:
            state = "green"
        row: dict[str, Any] = {
            "source": name,
            "last_run": _iso(run.started_at),
            "error": error,
            "note": note,
            "state": state,
        }
        if name == "scoring":
            row |= {k: counts.get(k, 0) for k in ("scored", "filtered", "failed", "left_new")}
        else:
            row |= {"found": counts.get("fetched", 0), "new": counts.get("new", 0)}
        rows.append(row)
    return rows


GMAIL_RUNS_TO_CHECK = 50


def gmail_sites(session: Session, since: datetime) -> list[dict[str, Any]]:
    """Per job site: emails read in the last run, jobs found, and failed emails
    that are still waiting in the inbox (they are tried again every run)."""
    read = dict(
        session.execute(
            select(ProcessedEmail.source, func.count())
            .where(ProcessedEmail.processed_at >= since)
            .group_by(ProcessedEmail.source)
        ).all()
    )
    failed = dict(
        session.execute(
            select(ProcessedEmail.source, func.count())
            .where(ProcessedEmail.status == "failed")
            .group_by(ProcessedEmail.source)
        ).all()
    )
    new_jobs = dict(
        session.execute(
            select(JobSource.source, func.count())
            .where(JobSource.seen_at >= since)
            .group_by(JobSource.source)
        ).all()
    )
    total_jobs = dict(
        session.execute(select(JobSource.source, func.count()).group_by(JobSource.source)).all()
    )
    sites = [
        {
            "site": site,
            "reader": True,
            "emails_last_run": read.get(site, 0),
            "jobs_last_run": new_jobs.get(site, 0),
            "jobs_total": total_jobs.get(site, 0),
            "failed_waiting": failed.get(site, 0),
        }
        for site in ALERT_SENDERS
    ]
    sites += [
        {"site": site, "reader": False, "emails_last_run": 0, "jobs_last_run": 0,
         "jobs_total": 0, "failed_waiting": 0}
        for site in SITES_WITHOUT_READER
    ]  # fmt: skip
    return sites


def gmail_status(session: Session, configured: bool) -> dict[str, Any]:
    """Last run that read the alerts inbox: counts, failed emails, per site, and when."""
    rows = session.scalars(select(Run).order_by(Run.id.desc()).limit(GMAIL_RUNS_TO_CHECK))
    last = next((r for r in rows if "gmail" in r.counts), None)
    if last is None:
        return {"configured": configured, "last_run": None, "sites": []}
    errors = {k: v for k, v in last.errors.items() if k == "gmail" or k.startswith("gmail:")}
    return {
        "configured": configured,
        "last_run": {
            "id": last.id,
            "started_at": _iso(last.started_at),
            "counts": last.counts["gmail"],
            "error": errors.get("gmail"),
            "failed_emails": len([k for k in errors if k.startswith("gmail:")]),
        },
        "sites": gmail_sites(session, last.started_at),
    }


def stats(
    session: Session, tz: str, now: datetime | None = None, gmail_configured: bool = False
) -> dict[str, Any]:
    day = delivery.today(tz)
    sent_today = session.scalar(
        select(func.count()).select_from(Delivery).where(Delivery.sent_on == day)
    )
    last = delivery.last_run(session)
    return {
        "goal": goal(session, tz, now),
        "statuses": delivery.status_counts(session),
        "sent_today": int(sent_today or 0),
        "followups_due": len(_due(session, now)),
        "paused": delivery.is_paused(session),
        "last_run": runs(session, 1)[0] if last else None,
        "gmail": gmail_status(session, gmail_configured),
        "sources": source_status(session, now),
        "run_now": schedule.run_now_state(session, now or datetime.now(UTC)),
    }


HR_CALL_GOAL = 2  # STRATEGY: at least 2 HR calls or shortlists


def goal(session: Session, tz: str, now: datetime | None = None) -> dict[str, int]:
    """Top bar: HR calls so far and applications since Monday (local time)."""
    now = now or datetime.now(UTC)
    local = now.astimezone(ZoneInfo(tz))
    monday = (local - timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    def moved_to(status: str, since: datetime | None = None) -> int:
        """Changes into `status`, less the ones undone."""
        total = 0
        for key, undo in (("to", False), ("from", True)):
            stmt = select(func.count()).where(
                Event.type == "status",
                Event.data[key].astext == status,
                Event.data["undo"].astext.is_(None)
                if not undo
                else Event.data["undo"].astext == "true",
            )
            if since is not None:
                stmt = stmt.where(Event.created_at >= since)
            total += int(session.scalar(stmt) or 0) * (-1 if undo else 1)
        return max(total, 0)

    return {
        "hr_calls": moved_to("hr_call"),
        "hr_call_goal": HR_CALL_GOAL,
        "applied_this_week": moved_to("applied", monday),
    }
