"""Nightly pipeline. Task 1.2: collect jobs from every source and store them without duplicates."""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Event, Job, JobSource, ProcessedEmail, Run
from app.services.dedupe import fingerprint, merge_description
from app.sources.base import RawJob, Source
from app.sources.http import safe_error

logger = logging.getLogger(__name__)

SaveOutcome = Literal["new", "merged", "seen"]


@dataclass
class SaveCounts:
    fetched: int = 0
    new: int = 0
    merged: int = 0
    seen: int = 0

    def add(self, outcome: SaveOutcome) -> None:
        setattr(self, outcome, getattr(self, outcome) + 1)


def _find_source_row(session: Session, raw: RawJob) -> JobSource | None:
    if raw.external_id is None:
        return None
    return session.scalar(
        select(JobSource).where(
            JobSource.source == raw.source, JobSource.external_id == raw.external_id
        )
    )


def _merge_into(session: Session, job: Job, raw: RawJob) -> None:
    text, level, upgraded = merge_description(
        job.description, job.description_level, raw.description, raw.description_level
    )
    job.description, job.description_level = text, level
    if upgraded and job.status != "new":
        # Scoring (task 1.4) uses this to score the job again.
        session.add(Event(job_id=job.id, type="description_upgraded", data={"source": raw.source}))
    job.location = job.location or raw.location
    job.salary_text = job.salary_text or raw.salary_text
    if raw.posted_at and (job.posted_at is None or raw.posted_at < job.posted_at):
        job.posted_at = raw.posted_at


def save_raw_job(session: Session, raw: RawJob) -> SaveOutcome:
    """Store one RawJob: match on (source, external_id), then on fingerprint, else create."""
    source_row = _find_source_row(session, raw)
    if source_row is not None:
        source_row.seen_at = datetime.now(UTC)
        _merge_into(session, session.get_one(Job, source_row.job_id), raw)
        session.flush()
        return "seen"

    fp = fingerprint(raw.company, raw.title, raw.location)
    job = session.scalar(select(Job).where(Job.fingerprint == fp))
    outcome: SaveOutcome = "merged"
    if job is None:
        outcome = "new"
        job = Job(
            fingerprint=fp,
            title=raw.title,
            company=raw.company,
            location=raw.location,
            url=raw.url,
            description=raw.description,
            description_level=raw.description_level if raw.description else "partial",
            posted_at=raw.posted_at,
            salary_text=raw.salary_text,
            apply_type=raw.apply_type,
        )
        session.add(job)
        session.flush()
    else:
        _merge_into(session, job, raw)
    session.add(
        JobSource(job_id=job.id, source=raw.source, external_id=raw.external_id, url=raw.url)
    )
    session.flush()
    return outcome


def save_raw_jobs(session: Session, raw_jobs: Iterable[RawJob]) -> SaveCounts:
    counts = SaveCounts()
    for raw in raw_jobs:
        counts.fetched += 1
        counts.add(save_raw_job(session, raw))
    return counts


def record_processed_emails(session: Session, result: object) -> None:
    """Upsert one processed_emails row per email a source read (Gmail only)."""
    for message in getattr(result, "processed", []):
        stmt = insert(ProcessedEmail).values(
            message_id=message.message_id, source=message.site, status=message.status
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[ProcessedEmail.message_id],
                set_={"status": stmt.excluded.status, "processed_at": datetime.now(UTC)},
            )
        )


def skipped_email_ids(session: Session) -> set[str]:
    """Emails an earlier run read and skipped (not an alert, or no jobs in it)."""
    from app.sources.gmail import SKIPPED_STATUSES

    rows = session.scalars(
        select(ProcessedEmail.message_id).where(
            ProcessedEmail.status.in_([*SKIPPED_STATUSES, "unknown_sender"])  # older name
        )
    )
    return set(rows)


def collect(session: Session, sources: Iterable[Source]) -> Run:
    """Fetch from every source and store jobs. One source failing never stops the run.

    run.errors holds real failures only; limits reached and skipped emails go to run.notes.
    """
    run = Run(counts={}, errors={}, notes={})
    session.add(run)
    session.commit()
    counts: dict[str, dict[str, int]] = {}
    errors: dict[str, str] = {}
    notes: dict[str, str] = {}
    for source in sources:
        try:
            if hasattr(source, "done_ids"):
                source.done_ids = skipped_email_ids(session)
            result = source.fetch()
            errors.update(result.errors)
            notes.update(getattr(result, "notes", {}))
            saved = save_raw_jobs(session, result.jobs)
            record_processed_emails(session, result)
            session.commit()
            counts[source.name] = vars(saved)
            processed = getattr(result, "processed", None)
            if processed is not None:  # an email source
                counts[source.name]["skipped_unknown"] = sum(
                    m.status == "skipped_unknown" for m in processed
                )
            after_save = getattr(source, "after_save", None)
            if after_save is not None:
                after_save(result)
        except Exception as exc:
            session.rollback()
            errors[source.name] = safe_error(exc)
            logger.warning("source %s failed: %s", source.name, errors[source.name])
    run.counts, run.errors, run.notes = counts, errors, notes
    run.finished_at = datetime.now(UTC)
    session.commit()
    return run
