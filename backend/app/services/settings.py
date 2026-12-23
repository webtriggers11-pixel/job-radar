"""Effective settings: backend/private/profile.yaml, overridden by dashboard edits.

The settings row (id = 1) stores only what the user changed in the dashboard:
  profile column  -> candidate
  filters column  -> {"filters": {...}, "scoring": {...}}
  schedule column -> {"times": {...}} (plus runtime markers such as "paused")
Sources (company lists, Adzuna searches) stay in profile.yaml.
"""

from typing import Any

from sqlalchemy import Engine, func
from sqlalchemy.orm import Session

from app.models import AppSettings
from app.profile import Candidate, Filters, Profile, ScheduleConfig, ScoringConfig, load_profile


def _row(session: Session) -> AppSettings | None:
    return session.get(AppSettings, 1)


def overrides(row: AppSettings | None) -> dict[str, dict[str, Any]]:
    if row is None:
        return {}
    filters = row.filters or {}
    return {
        "candidate": row.profile or {},
        "filters": filters.get("filters") or {},
        "scoring": filters.get("scoring") or {},
        "schedule": (row.schedule or {}).get("times") or {},
    }


def merge(base: Profile, changes: dict[str, dict[str, Any]]) -> Profile:
    data = base.model_dump()
    for section, values in changes.items():
        if values:
            data[section] = {**data[section], **values}
    return Profile.model_validate(data)


def effective_profile(session: Session, base: Profile | None = None) -> Profile:
    return merge(base or load_profile(), overrides(_row(session)))


def load_effective(engine: Engine, base: Profile | None = None) -> Profile:
    with Session(engine) as session:
        return effective_profile(session, base)


def save(
    session: Session,
    *,
    candidate: Candidate,
    filters: Filters,
    scoring: ScoringConfig,
    schedule: ScheduleConfig,
) -> None:
    """Store the dashboard's values. Validated by the Pydantic models already."""
    row = _row(session)
    if row is None:
        row = AppSettings(id=1, profile={}, filters={}, schedule={}, common_answers={})
        session.add(row)
    row.profile = candidate.model_dump()
    row.filters = {"filters": filters.model_dump(), "scoring": scoring.model_dump()}
    row.schedule = {**(row.schedule or {}), "times": schedule.model_dump()}
    row.updated_at = func.now()
    session.flush()
