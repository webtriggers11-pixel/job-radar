"""Run the job collector once.

python -m app.collect            collect from every configured source and save
python -m app.collect --dry-run  fetch and parse only; nothing is saved
python -m app.collect --source gmail [--dry-run]   one source only
"""

import argparse
import logging
import sys
from datetime import UTC, datetime

import httpx
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_engine
from app.llm.client import build_client
from app.llm.extract import make_email_extractor
from app.models import Run
from app.profile import Profile, load_profile
from app.services import rules
from app.services.pipeline import collect
from app.services.schedule import expire_old_jobs, mark_no_response, run_lock
from app.services.scoring import ScoreRunResult, process_jobs
from app.sources.adzuna import AdzunaSource
from app.sources.ashby import AshbySource
from app.sources.base import Source
from app.sources.gmail import GmailSource
from app.sources.greenhouse import GreenhouseSource
from app.sources.http import make_client
from app.sources.lever import LeverSource
from app.sources.smartrecruiters import SmartRecruitersSource
from app.sources.workable import WorkableSource

logger = logging.getLogger("collect")


def build_sources(profile: Profile, settings: Settings, client: httpx.Client) -> list[Source]:
    cfg = profile.sources
    delay = cfg.request_delay_seconds
    sources: list[Source] = [
        GreenhouseSource(client, cfg.greenhouse, delay),
        LeverSource(client, cfg.lever, delay),
        AshbySource(client, cfg.ashby, delay),
        WorkableSource(client, cfg.workable, delay, max_days_old=profile.filters.max_age_days),
        SmartRecruitersSource(
            client,
            cfg.smartrecruiters,
            delay,
            wanted=lambda title: rules.title_reason(title, profile.filters) is None,
            max_days_old=profile.filters.max_age_days,
        ),
    ]
    if settings.alerts_gmail_address and settings.alerts_gmail_app_password:
        password = settings.alerts_gmail_app_password.get_secret_value()
        llm = build_client(settings, client, profile.scoring.delay_seconds)
        extractor = make_email_extractor(llm) if llm else None
        sources.append(GmailSource(settings.alerts_gmail_address, password, extractor=extractor))
    else:
        logger.warning("ALERTS_GMAIL_ADDRESS/APP_PASSWORD missing; Gmail skipped")
    if cfg.adzuna.all_searches():
        if settings.adzuna_app_id and settings.adzuna_app_key:
            key = settings.adzuna_app_key.get_secret_value()
            sources.append(AdzunaSource(client, cfg.adzuna, settings.adzuna_app_id, key, delay))
        else:
            logger.warning("Adzuna searches configured but ADZUNA_APP_ID/KEY missing; skipped")
    return sources


class RunLocked(RuntimeError):
    pass


def run_all(engine: Engine, profile: Profile, settings: Settings) -> tuple[Run, ScoreRunResult]:
    """Collect, filter, score and expire old jobs. Used by /run and the nightly schedule.

    Only one run at a time (PostgreSQL advisory lock); raises RunLocked otherwise.
    The run counts as complete once counts has a 'scoring' entry.
    """
    with run_lock(engine) as got:
        if not got:
            raise RunLocked("another run is going")
        with make_client() as client, Session(engine) as session:
            run = collect(session, build_sources(profile, settings, client))
            llm = build_client(settings, client, profile.scoring.delay_seconds)
            result = process_jobs(session, profile, llm)
            now = datetime.now(UTC)
            expired = expire_old_jobs(session, profile.filters.max_age_days, now)
            no_response = mark_no_response(session, now)
            run.counts = {
                **run.counts,
                "scoring": {
                    "filtered": sum(result.filtered.values()),
                    "scored": len(result.scored),
                    "failed": result.failed,
                    "left_new": result.left_new,
                    "expired": expired,
                    "no_response": no_response,
                },
            }
            if result.stopped:
                run.errors = {**run.errors, "scoring": result.stopped}
            run.finished_at = now
            session.commit()
            session.refresh(run)
            session.expunge(run)
    return run, result


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="python -m app.collect")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--source", help="run only this source, e.g. gmail")
    args = parser.parse_args(argv)

    with make_client() as client:
        sources = build_sources(load_profile(), get_settings(), client)
        if args.source:
            sources = [s for s in sources if s.name == args.source]
            if not sources:
                print(f"Source {args.source!r} is not enabled (for gmail: set ALERTS_GMAIL_*).")
                return 1
        if args.dry_run:
            for source in sources:
                result = source.fetch()
                print(f"{source.name}: {len(result.jobs)} jobs, errors: {result.errors or 'none'}")
            return 0
        with Session(get_engine()) as session:
            run = collect(session, sources)
            print(f"Run {run.id}")
            for name, c in run.counts.items():
                print(
                    f"  {name}: fetched {c['fetched']}, new {c['new']}, "
                    f"merged {c['merged']}, seen {c['seen']}"
                )
            for key, message in run.errors.items():
                print(f"  ERROR {key}: {message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
