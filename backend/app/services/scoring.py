"""Filter new jobs, then score the rest with AI. See TDD sections 8 and 9.

The AI gives skills, experience and role points. Python checks them, keeps only
matched skills that are really in the profile, adds location points and the total.
"""

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.client import AllProvidersFailed
from app.llm.prompts import SCORE_PROMPT_VERSION, SCORE_SYSTEM, score_user_prompt
from app.llm.schemas import SCORE_SCHEMA, ScoreOutput
from app.models import Event, Job, Score
from app.profile import Profile, ScoringConfig
from app.services import rules
from app.services.actions import change_status
from app.services.dedupe import normalise

logger = logging.getLogger(__name__)

MAX_LISTED_SKILLS = 8
# Other ways a posting names a profile skill (keys are normalised profile skills or parts).
SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "postgresql": ("postgres", "psql"),
    "django rest framework": ("django", "drf"),
    "rest apis": ("rest", "restful", "api", "apis"),
    "microservices": ("microservice", "micro services"),
    "llm apis": ("llm", "llms", "openai", "gpt", "large language model"),
    "jwt": ("jwt", "json web token"),
    "oauth2": ("oauth", "oauth 2", "oidc"),
    "azure ad": ("entra", "active directory"),
    "rbac": ("role based access", "access control"),
    "alembic migrations": ("alembic",),
    "llm evaluation": ("evals", "llm evaluation", "evaluation"),
    "rag": ("retrieval augmented", "retrieval-augmented"),
    "pgvector": ("vector database", "vector db", "vector search"),
    "aws s3": ("s3", "aws"),
    "next js": ("nextjs",),
    "linux": ("unix",),
}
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


def filter_job(session: Session, job: Job, profile: Profile, now: datetime) -> str | None:
    fill_experience(job)
    reason = rules.check(job, profile.filters, profile.candidate, now)
    if reason:
        code, detail = split_reason(reason)
        extra = {"detail": detail} if detail else {}
        change_status(session, job, "filtered_out", reason=code, **extra)
    return reason


# ----------------------------------------------------------------- scoring


def _skill_keys(skill: str) -> set[str]:
    """'JWT / OAuth2 / Azure AD' -> {'jwt oauth2 azure ad', 'jwt', 'oauth2', 'azure ad'}."""
    keys = {normalise(skill)}
    keys.update(normalise(part) for part in skill.replace("(", "/").replace(")", "").split("/"))
    return {k for k in keys if k}


def keep_profile_skills(
    names: list[str], profile_skills: list[str], limit: int = MAX_LISTED_SKILLS
) -> list[str]:
    """Drop any 'matched' skill the profile does not have, so the AI cannot add skills."""
    known = [_skill_keys(s) for s in profile_skills]
    kept: list[str] = []
    for name in names:
        key = normalise(name)
        if not key or any(key == normalise(k) for k in kept):
            continue
        for keys in known:
            if any(key == k or f" {key} " in f" {k} " or f" {k} " in f" {key} " for k in keys):
                kept.append(name.strip())
                break
    return kept[:limit]


def mentioned_in(skill: str, text: str) -> bool:
    """True if the posting text names the skill, one of its parts, or an alias."""
    keys = _skill_keys(skill)
    for key in list(keys):
        keys.update(SKILL_ALIASES.get(key, ()))
    padded = f" {text} "
    return any(f" {normalise(k)} " in padded for k in keys if normalise(k))


def _clean_list(names: list[str], profile_skills: list[str]) -> list[str]:
    """Missing skills, without any the profile has (the AI sometimes lists those)."""
    have = keep_profile_skills(names, profile_skills, limit=len(names))
    seen, out = {h.lower() for h in have}, []
    for name in names:
        name = " ".join(str(name).split())[:60]
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out[:MAX_LISTED_SKILLS]


def capped_total(parts_total: int, description_level: str | None, scoring: ScoringConfig) -> int:
    """Full jobs keep their total; Rough ones (partial description) are capped."""
    if description_level == "full":
        return parts_total
    return min(parts_total, scoring.rough_max_score)


def build_score(job: Job, output: ScoreOutput, model: str, profile: Profile) -> Score:
    location = rules.location_points(job.location, job.title, profile.filters)
    posting = normalise(f"{job.title} {job.description or ''}")
    parts = output.skills + output.experience + output.role + location
    return Score(
        job_id=job.id,
        total=capped_total(parts, job.description_level, profile.scoring),
        skills=output.skills,
        experience=output.experience,
        role=output.role,
        location=location,
        matched_skills=[
            s
            for s in keep_profile_skills(
                output.matched_skills, profile.candidate.skills.all(), limit=50
            )
            if mentioned_in(s, posting)
        ][:MAX_LISTED_SKILLS],
        missing_skills=_clean_list(output.missing_skills, profile.candidate.skills.all()),
        reason=" ".join(output.reason.split())[:300],
        model=model[:100],
        prompt_version=SCORE_PROMPT_VERSION,
    )


def score_job(session: Session, job: Job, profile: Profile, client: Generator) -> Score:
    """One AI call (with fallback). Raises AllProvidersFailed; the job then stays as it was."""
    prompt = score_user_prompt(
        profile.candidate,
        title=job.title,
        company=job.company,
        location=job.location,
        description=job.description,
        level=job.description_level,
        max_chars=profile.scoring.description_chars,
    )
    output, model = client.generate(SCORE_SYSTEM, prompt, SCORE_SCHEMA, ScoreOutput)
    score = build_score(job, output, model, profile)
    session.add(score)
    session.flush()
    if job.status == "new":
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
    for job in _new_jobs(session):
        if job.id in restored:
            passed.append(job)
            continue
        reason = filter_job(session, job, profile, now)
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
            result.scored.append(score_job(session, job, profile, client))  # type: ignore[arg-type]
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
    for prefix in ("location:", "remote outside India", "title_keyword"):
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
    score = score_job(session, job, profile, client)
    warning = rules.check(job, profile.filters, profile.candidate, datetime.now(UTC))
    return RescoreResult(score, warning)


@dataclass
class RecomputeResult:
    checked: int = 0
    changed: int = 0


def recompute_scores(session: Session, profile: Profile) -> RecomputeResult:
    """Apply the current location points and Rough cap to every job's latest score.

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
        location = rules.location_points(job.location, job.title, profile.filters)
        parts = score.skills + score.experience + score.role + location
        total = capped_total(parts, job.description_level, profile.scoring)
        if (location, total) == (score.location, score.total):
            continue
        change = {"from": score.total, "to": total, "location": location}
        session.add(Event(job_id=job.id, type="score_adjusted", data=change))
        score.location, score.total = location, total
        result.changed += 1
    session.flush()
    return result
