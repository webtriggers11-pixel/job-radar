"""Run the job collector once.

python -m app.collect            collect from every configured source and save
python -m app.collect --dry-run  fetch and parse only; nothing is saved
"""

import argparse
import logging
import sys

import httpx
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_engine
from app.profile import Profile, load_profile
from app.services.pipeline import collect
from app.sources.adzuna import AdzunaSource
from app.sources.ashby import AshbySource
from app.sources.base import Source
from app.sources.gmail import GmailSource
from app.sources.greenhouse import GreenhouseSource
from app.sources.http import make_client
from app.sources.lever import LeverSource

logger = logging.getLogger("collect")


def build_sources(profile: Profile, settings: Settings, client: httpx.Client) -> list[Source]:
    cfg = profile.sources
    delay = cfg.request_delay_seconds
    sources: list[Source] = [
        GreenhouseSource(client, cfg.greenhouse, delay),
        LeverSource(client, cfg.lever, delay),
        AshbySource(client, cfg.ashby, delay),
    ]
    if settings.alerts_gmail_address and settings.alerts_gmail_app_password:
        password = settings.alerts_gmail_app_password.get_secret_value()
        # AI extraction fallback is connected with the LLM client in task 1.4.
        sources.append(GmailSource(settings.alerts_gmail_address, password))
    else:
        logger.warning("ALERTS_GMAIL_ADDRESS/APP_PASSWORD missing; Gmail skipped")
    if cfg.adzuna.searches:
        if settings.adzuna_app_id and settings.adzuna_app_key:
            key = settings.adzuna_app_key.get_secret_value()
            sources.append(AdzunaSource(client, cfg.adzuna, settings.adzuna_app_id, key, delay))
        else:
            logger.warning("Adzuna searches configured but ADZUNA_APP_ID/KEY missing; skipped")
    return sources


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="python -m app.collect")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    with make_client() as client:
        sources = build_sources(load_profile(), get_settings(), client)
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
