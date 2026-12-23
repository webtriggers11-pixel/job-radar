"""Worker process: the Telegram bot (task 1.5) and the schedule (task 1.6).

Run exactly one instance: Telegram long polling allows only one reader per bot.
"""

import logging

import httpx

from app.collect import run_all
from app.config import get_settings
from app.db import get_engine
from app.models import Run
from app.profile import load_profile
from app.services.scoring import ScoreRunResult
from app.services.settings import load_effective
from app.telegram import jobs
from app.telegram.bot import BotDeps, build_application

logger = logging.getLogger("worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # httpx logs request URLs at INFO, and Telegram URLs contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings, profile, engine = get_settings(), load_profile(), get_engine()

    def run_job() -> tuple[Run, ScoreRunResult]:
        return run_all(engine, load_effective(engine, profile), settings)

    with httpx.Client() as http:
        deps = BotDeps(settings, profile, engine, http, run_job)
        app = build_application(deps)
        jobs.register(app)
        logger.info("worker started; Telegram bot polling, schedule %s", profile.schedule)
        app.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
