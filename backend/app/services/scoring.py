"""Filter new jobs, then score the rest with AI. See TDD sections 8 and 9.

The AI gives skills, experience and role points. Python checks them, keeps only
matched skills that are really in the profile, adds location points and the total.
"""

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.client import AllProvidersFailed
from app.llm.prompts import SCORE_PROMPT_VERSION, SCORE_SYSTEM, score_user_prompt
from app.llm.schemas import SCORE_SCHEMA, ScoreOutput
from app.models import Event, Job, Score
from app.profile import Profile, ScoringConfig
from app.services import fit, rules
from app.services.actions import can_change, change_status
from app.services.dedupe import normalise, normalise_company

logger = logging.getLogger(__name__)

MAX_FAILURES_IN_A_ROW = 3  # something is wrong (network, keys); stop and try next run


class Generator(Protocol):
    def generate[T](self, system: str, user: str, schema: dict, cls: type[T]) -> tuple[T, str]: ...


@dataclass
class ScoreRunResult:
    filtered: Counter[str] = field(default_factory=Counter)
    scored: list[Score] = field(default_factory=list)
    failed: int = 0
    left_new: int = 0
    stopped: str | None = None


# --------------------------------------------------------------- filtering


def fill_experience(job: Job) -> None:
    """Take required years from the text when no source gave them."""
    if job.min_exp is None:
        job.min_exp, found_max = rules.parse_experience(job.title, job.description)
        job.max_exp = job.max_exp if job.max_exp is not None else found_max


def split_reason(reason: str) -> tuple[str, str | None]:
    """'title_keyword: has java' -> ('title_keyword', 'has java'). Other reasons stay whole."""
    code, _, detail = reason.partition(": ")
    if code == rules.TITLE_KEYWORD:
        return code, detail or None
    return reason, None


def restored_job_ids(session: Session) -> set[int]:
    """Jobs the user restored from filtered_out. The rules never reject them again."""
    return set(
        session.scalars(
            select(Event.job_id).where(
                Event.type == "status", Event.data["from"].astext == "filtered_out"
            )
        )
    )


REAPPLY_DAYS = 90  # STRATEGY section 3: same company and title applied recently
ALREADY_APPLIED = "already applied"


def applied_key(company: str, title: str) -> tuple[str, str]:
    return normalise_company(company), normalise(title)


def recently_applied(session: Session, now: datetime) -> set[tuple[str, str]]:
    """(company, title) of jobs applied to in the last 90 days, in any city."""
    since = now - timedelta(days=REAPPLY_DAYS)
    rows = session.execute(
        select(Job.company, Job.title)
        .join(Event, Event.job_id == Job.id)
        .where(
            Event.type == "status",
            Event.data["to"].astext == "applied",
            Event.created_at >= since,
        )
    )
    return {applied_key(company, title) for company, title in rows}


def filter_job(
    session: Session,
    job: Job,
    profile: Profile,
    now: datetime,
    applied: set[tuple[str, str]] | None = None,
) -> str | None:
    fill_experience(job)
    reason = rules.check(job, profile.filters, profile.candidate, now)
    if reason is None and applied and applied_key(job.company, job.title) in applied:
        reason = f"{ALREADY_APPLIED}: same company and title in the last {REAPPLY_DAYS} days"
    if reason:
        code, detail = split_reason(reason)
        extra = {"detail": detail} if detail else {}
        change_status(session, job, "filtered_out", reason=code, **extra)
    else:
        add_high_pay_note(session, job)
    return reason


def add_high_pay_note(session: Session, job: Job) -> None:
    """Very high pay alone is not a scam: keep the job, warn the user once."""
    note = rules.high_pay_note(job.company, job.description, job.salary_text)
    if not note:
        return
    exists = session.scalar(
        select(Event.id).where(
            Event.job_id == job.id, Event.type == "note", Event.data["text"].astext == note
        )
    )
    if exists is None:
        session.add(Event(job_id=job.id, type="note", data={"text": note, "by": "system"}))


RECHECK_STATUSES = ("scored", "sent")  # never applied, saved, skipped or later


@dataclass
class RecheckResult:
    checked: int = 0
    rejected: Counter[str] = field(default_factory=Counter)
    notes: int = 0
    examples: list[tuple[str, str, str]] = field(default_factory=list)  # reason, title, company


def recheck_open_jobs(session: Session, profile: Profile, now: datetime) -> RecheckResult:
    """Run today's filter rules again on scored and sent jobs (after new rules were added).

    Jobs that fail move to filtered_out with the reason, so they show under Rejected
    and can be restored. Age is left to the nightly expiry. Jobs the user restored
    before are not touched. The caller commits.
    """
    result = RecheckResult()
    filters = profile.filters.model_copy(update={"max_age_days": 36500})
    applied = recently_applied(session, now)
    restored = restored_job_ids(session)
    jobs = session.scalars(
        select(Job).where(Job.status.in_(RECHECK_STATUSES)).order_by(Job.id)
    ).all()
    for job in jobs:
        if job.id in restored:
            continue
        result.checked += 1
        fill_experience(job)
        reason = rules.check(job, filters, profile.candidate, now)
        if reason is None and applied_key(job.company, job.title) in applied:
            reason = f"{ALREADY_APPLIED}: same company and title in the last {REAPPLY_DAYS} days"
        if reason:
            code, detail = split_reason(reason)
            extra = {"detail": detail} if detail else {}
            change_status(session, job, "filtered_out", reason=code, by="recheck", **extra)
            result.rejected[_reason_group(reason)] += 1
            result.examples.append((reason, job.title, job.company))
        else:
            before = session.new.copy()
            add_high_pay_note(session, job)
            result.notes += len(session.new - before)
    session.flush()
    return result


# ----------------------------------------------------------------- scoring


def capped_total(parts_total: int, description_level: str | None, scoring: ScoringConfig) -> int:
    """Full jobs keep their total; Rough ones (partial description) are capped."""
    if description_level == "full":
        return parts_total
    return min(parts_total, scoring.rough_max_score)


NOT_A_LANGUAGE = ("", "unknown", "not stated", "none", "n a")


def wrong_language(primary_language: str) -> str | None:
    """The AI's main language when it is not Python, e.g. 'Java'; else None."""
    key = normalise(primary_language)
    if key in NOT_A_LANGUAGE or "python" in key.split():
        return None
    return " ".join(primary_language.split())[:40]


def screening_parts(job: Job, profile: Profile, now: datetime) -> tuple[dict[str, int], bool]:
    """Experience 15, title 10, location and notice 10, freshness 5. Returns (parts, clash)."""
    candidate = profile.candidate
    location, clash = fit.location_notice_points(
        job.location, job.title, job.description, profile.filters, candidate.notice_period_days
    )
    parts = {
        "experience": fit.experience_points(job.min_exp, job.max_exp, candidate.experience_years),
        "title": fit.title_points(job.title),
        "location": location,
        "freshness": fit.freshness_points(job.posted_at, now),
    }
    if fit.title_must(job.title):
        parts["title_must"] = -fit.TITLE_MUST_POINTS
    return parts, clash


def build_score(
    job: Job, output: ScoreOutput, model: str, profile: Profile, now: datetime | None = None
) -> Score:
    """STRATEGY section 4: technical 60 (mandatory 35, preferred 10, role and domain 15)
    + screening 40. Rough totals are capped; `estimate` keeps the points before the cap."""
    now = now or datetime.now(UTC)
    full = job.description_level == "full"
    mandatory = fit.match_skills(
        output.mandatory_skills, profile.candidate, 0 if full else fit.MIN_SLOTS
    )
    preferred = fit.match_skills(output.preferred_skills, profile.candidate)
    if not output.preferred_skills:
        preferred.share = 1.0 if full else fit.UNKNOWN_SHARE  # nothing extra asked for
    domain = fit.domain_bonus(job.title, job.description)
    tech = {
        "mandatory": round(fit.MANDATORY_POINTS * mandatory.share),
        "preferred": round(fit.PREFERRED_POINTS * preferred.share),
        "role": min(output.role, fit.ROLE_AI_POINTS) + domain,
    }
    screen, clash = screening_parts(job, profile, now)
    technical, screening = sum(tech.values()), max(0, sum(screen.values()))
    estimate = technical + screening
    risks = fit.merge_risks(
        fit.screening_risks(job.min_exp, clash, fit.flask_only(output.mandatory_skills))
        + [r for r in [fit.title_must(job.title)] if r],
        fit.ai_risks(output.risks),
    )
    matched = list(dict.fromkeys(mandatory.matched + preferred.matched))
    return Score(
        job_id=job.id,
        total=capped_total(estimate, job.description_level, profile.scoring),
        technical=technical,
        screening=screening,
        estimate=estimate,
        # Older columns, kept filled so older views still read sensibly.
        skills=tech["mandatory"] + tech["preferred"],
        experience=screen["experience"],
        role=tech["role"],
        location=screen["location"],
        matched_skills=matched[: fit.MAX_LISTED],
        missing_skills=(mandatory.missing + preferred.missing)[: fit.MAX_LISTED],
        details={
            "parts": {**tech, "domain": domain, **screen},
            "mandatory": {"matched": mandatory.matched, "missing": mandatory.missing},
            "preferred": {"matched": preferred.matched, "missing": preferred.missing},
            "risks": risks,
            "primary_language": " ".join(output.primary_language.split())[:40],
        },
        reason=" ".join(output.reason.split())[:300],
        model=model[:100],
        prompt_version=SCORE_PROMPT_VERSION,
    )


WRONG_LANGUAGE = "wrong primary language"
SCREENING_PARTS = ("experience", "title", "location", "freshness", "title_must")


def score_job(
    session: Session,
    job: Job,
    profile: Profile,
    client: Generator,
    reject_language: bool = True,
    now: datetime | None = None,
) -> Score:
    """One AI call (with fallback). Raises AllProvidersFailed; the job then stays as it was.

    When a full description's main language is not Python (STRATEGY 3, checked again
    after the AI), the job moves to filtered_out, if its status allows it.
    """
    prompt = score_user_prompt(
        profile.candidate,
        title=job.title,
        company=job.company,
        location=job.location,
        description=job.description,
        level=job.description_level,
        max_chars=profile.scoring.description_chars,
        url=job.url,
    )
    output, model = client.generate(SCORE_SYSTEM, prompt, SCORE_SCHEMA, ScoreOutput)
    score = build_score(job, output, model, profile, now)
    session.add(score)
    session.flush()
    language = wrong_language(output.primary_language)
    if (
        reject_language
        and language
        and job.description_level == "full"
        and can_change(job.status, "filtered_out")
    ):
        change_status(session, job, "filtered_out", reason=f"{WRONG_LANGUAGE}: {language}", by="ai")
    elif job.status == "new":
        change_status(session, job, "scored", score_id=score.id, total=score.total)
    return score


def jobs_to_rescore(session: Session) -> list[Job]:
    """Scored jobs whose description became full after their newest score."""
    last_score = (
        select(Score.job_id, func.max(Score.created_at).label("at"))
        .group_by(Score.job_id)
        .subquery()
    )
    upgraded = (
        select(Event.job_id)
        .join(last_score, last_score.c.job_id == Event.job_id)
        .where(Event.type == "description_upgraded", Event.created_at > last_score.c.at)
    )
    return list(
        session.scalars(
            select(Job).where(Job.id.in_(upgraded), Job.status.in_(("scored", "sent", "saved")))
        )
    )


def _new_jobs(session: Session) -> list[Job]:
    return list(
        session.scalars(
            select(Job)
            .where(Job.status == "new")
            .order_by(Job.posted_at.desc().nulls_last(), Job.first_seen_at.desc(), Job.id)
        )
    )


def process_jobs(
    session: Session,
    profile: Profile,
    client: Generator | None,
    limit: int | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> ScoreRunResult:
    """Filter every new job, then score up to `limit` of the rest, newest first.

    Commits after each job so a crash keeps the work done. Jobs not scored stay
    `new` for the next run. With commit=False nothing is committed (dry run).
    """
    save = session.commit if commit else session.flush
    now = now or datetime.now(UTC)
    result = ScoreRunResult()
    passed: list[Job] = []
    restored = restored_job_ids(session)
    applied = recently_applied(session, now)
    for job in _new_jobs(session):
        if job.id in restored:
            passed.append(job)
            continue
        reason = filter_job(session, job, profile, now, applied)
        if reason:
            result.filtered[_reason_group(reason)] += 1
        else:
            passed.append(job)
    save()

    queue = jobs_to_rescore(session) + passed
    limit = profile.scoring.max_jobs_per_run if limit is None else limit
    if client is None:
        result.stopped = "no AI provider configured"
        queue = []
    in_a_row = 0
    for job in queue:
        if len(result.scored) >= limit:
            break
        try:
            result.scored.append(score_job(session, job, profile, client, now=now))  # type: ignore[arg-type]
            save()
            in_a_row = 0
        except AllProvidersFailed as exc:
            session.rollback()
            result.failed += 1
            in_a_row += 1
            logger.warning("could not score job %s: %s", job.id, exc)
            if exc.rate_limited:
                result.stopped = "all AI providers rate limited"
                break
            if in_a_row >= MAX_FAILURES_IN_A_ROW:
                result.stopped = f"{in_a_row} failures in a row: {exc}"
                break
    result.left_new = sum(1 for j in passed if j.status == "new")
    return result


def _reason_group(reason: str) -> str:
    """'location: Bengaluru' -> 'location', for the run summary."""
    for prefix in (
        "location:",
        "remote outside India",
        "title_keyword",
        "scam:",
        "product specialist:",
        "wrong primary language:",
        "senior title:",
        f"{ALREADY_APPLIED}:",
    ):
        if reason.startswith(prefix):
            return prefix.rstrip(":")
    return reason


# ------------------------------------------------------- pasted description

MIN_PASTED_CHARS = 200  # a shorter reply is a note, not a description
MAX_PASTED_CHARS = 20000


@dataclass
class RescoreResult:
    score: Score
    warning: str | None  # a rule the new text fails, e.g. "needs 6+ years"


def rescore_from_text(
    session: Session, job: Job, text: str, profile: Profile, client: Generator
) -> RescoreResult:
    """The user pasted the full description: save it as full and score again.

    Raises AllProvidersFailed; then nothing is saved. The job keeps its status;
    if the new text fails a rule, that is returned as a warning for the user.
    """
    job.description = text.strip()[:MAX_PASTED_CHARS]
    job.description_level = "full"
    job.min_exp, job.max_exp = rules.parse_experience(job.title, job.description)
    session.add(Event(job_id=job.id, type="description_pasted", data={"chars": len(text)}))
    score = score_job(session, job, profile, client, reject_language=False)
    warning = rules.check(job, profile.filters, profile.candidate, datetime.now(UTC))
    language = wrong_language(score.details.get("primary_language", ""))
    if warning is None and language:
        warning = f"{WRONG_LANGUAGE}: {language}"
    return RescoreResult(score, warning)


@dataclass
class RecomputeResult:
    checked: int = 0
    changed: int = 0


def recompute_scores(session: Session, profile: Profile) -> RecomputeResult:
    """Apply the current location and title points, title risks and Rough cap to every
    job's latest score.

    No AI calls: the AI parts (skills, experience, role) are kept. Changed scores are
    updated in place and a "score_adjusted" event records the old and new totals.
    """
    result = RecomputeResult()
    latest = (
        select(Score)
        .distinct(Score.job_id)
        .order_by(Score.job_id, Score.created_at.desc(), Score.id.desc())
    )
    for score in session.scalars(latest).all():
        job = session.get_one(Job, score.job_id)
        result.checked += 1
        if score.estimate is not None and score.technical is not None:
            parts = dict(score.details.get("parts", {}))
            location, _ = fit.location_notice_points(
                job.location,
                job.title,
                job.description,
                profile.filters,
                profile.candidate.notice_period_days,
            )
            parts["location"] = location
            parts["title"] = fit.title_points(job.title)
            must = fit.title_must(job.title)
            if must:
                parts["title_must"] = -fit.TITLE_MUST_POINTS
            screening = max(0, sum(parts.get(k, 0) for k in SCREENING_PARTS))
            risks = fit.merge_risks([must] if must else [], score.details.get("risks", []))
            estimate = score.technical + screening
        else:  # score-v3 and older
            location = rules.location_points(job.location, job.title, profile.filters)
            screening = None
            estimate = score.skills + score.experience + score.role + location
            risks = score.details.get("risks", [])
        total = capped_total(estimate, job.description_level, profile.scoring)
        old_risks = score.details.get("risks", [])
        same_estimate = screening is None or estimate == score.estimate  # older: no estimate
        if (location, total) == (score.location, score.total) and same_estimate:
            if risks != old_risks:  # a new risk only; the score stays
                score.details = {**score.details, "risks": risks}
                result.changed += 1
            continue
        change = {"from": score.total, "to": total, "location": location}
        session.add(Event(job_id=job.id, type="score_adjusted", data=change))
        score.location, score.total = location, total
        if screening is not None:
            score.screening, score.estimate = screening, estimate
            score.details = {**score.details, "parts": parts, "risks": risks}
        result.changed += 1
    session.flush()
    return result
