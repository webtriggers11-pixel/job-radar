"""Scheduled jobs in the worker (PRD section 5, TDD section 14), on the bot's job queue.

Asia/Kolkata times from profile.yaml `schedule`:
  nightly run 02:00, morning jobs 08:30, evening reminder 21:00, Sunday list 11:00.

- /pause stops all of them.
- Missed-run recovery: on start, a missed nightly run runs now, then any message
  that is due today and not sent yet.
- Failures are reported in Telegram. Each message goes out at most once a day.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from telegram.ext import Application, ContextTypes

from app.collect import RunLocked
from app.models import Delivery, Job
from app.services import delivery, schedule
from app.telegram import messages
from app.telegram.bot import BotDeps, deps_of, render, send_to, send_today, weekly_report

logger = logging.getLogger(__name__)

SUNDAY = 0  # python-telegram-bot counts days from Sunday = 0
STARTUP_DELAY_SECONDS = 10
RESCHEDULE_CHECK_SECONDS = 300
RUN_NOW_CHECK_SECONDS = 60


def _times(deps: BotDeps) -> dict[str, time]:
    cfg = deps.profile.schedule
    return {
        name: schedule.parse_hhmm(getattr(cfg, name))
        for name in ("nightly", "morning", "evening", "sunday")
    }


def _paused(deps: BotDeps) -> bool:
    with Session(deps.engine) as session:
        return delivery.is_paused(session)


def _last(deps: BotDeps, key: str) -> Any:
    with Session(deps.engine) as session:
        return schedule.last_sent(session, key)


def _mark(deps: BotDeps, key: str) -> None:
    with Session(deps.engine) as session:
        schedule.mark_sent_today(session, key, schedule.local_now(deps.settings.tz).date())
        session.commit()


async def _report(context: ContextTypes.DEFAULT_TYPE, deps: BotDeps, text: str) -> None:
    try:
        await send_to(context.bot, deps.chat_id, text)
    except Exception:  # Telegram itself may be down; the log has it
        logger.exception("could not send a failure message")


# ------------------------------------------------------------------ jobs


async def nightly(context: ContextTypes.DEFAULT_TYPE) -> None:
    deps = deps_of(context)
    if await asyncio.to_thread(_paused, deps):
        logger.info("nightly run skipped: paused")
        return
    if deps.run_lock.locked():
        logger.info("nightly run skipped: a /run is going")
        return
    async with deps.run_lock:
        try:
            run, result = await asyncio.to_thread(deps.run_job)
        except RunLocked:
            logger.info("nightly run skipped: another run holds the lock")
            return
        except Exception as exc:
            logger.exception("nightly run failed")
            await _report(
                context, deps, messages.esc(f"⚠️ Nightly run failed: {type(exc).__name__}")
            )
            return
    if run.errors:
        await _report(context, deps, "⚠️ Nightly run had problems.\n" + messages.run_summary(run))


def _take_request(deps: BotDeps) -> bool:
    with Session(deps.engine) as session:
        requested = schedule.take_run_request(session)
        session.commit()
        return requested is not None


async def run_now(context: ContextTypes.DEFAULT_TYPE) -> None:
    """A Run now from the dashboard. Runs even when paused, like /run; reports only problems."""
    deps = deps_of(context)
    if deps.run_lock.locked():
        return  # a run is going; the request waits for the next check
    if not await asyncio.to_thread(_take_request, deps):
        return
    logger.info("run requested from the dashboard")
    async with deps.run_lock:
        try:
            run, _ = await asyncio.to_thread(deps.run_job)
        except RunLocked:
            logger.info("requested run skipped: another run holds the lock")
            return
        except Exception as exc:
            logger.exception("requested run failed")
            await _report(context, deps, messages.esc(f"⚠️ Run failed: {type(exc).__name__}"))
            return
    if run.errors:
        await _report(context, deps, "⚠️ Run had problems.\n" + messages.run_summary(run))


def _sent_today(deps: BotDeps) -> bool:
    day = schedule.local_now(deps.settings.tz).date()
    with Session(deps.engine) as session:
        n = session.scalar(
            select(func.count()).select_from(Delivery).where(Delivery.sent_on == day)
        )
        return bool(n)


async def morning(context: ContextTypes.DEFAULT_TYPE) -> None:
    deps = deps_of(context)
    now = schedule.local_now(deps.settings.tz)
    if await asyncio.to_thread(_paused, deps):
        return
    last = await asyncio.to_thread(_last, deps, "morning")
    if not schedule.message_due(now, _times(deps)["morning"], last):
        return
    try:
        if not await asyncio.to_thread(_sent_today, deps):  # /today may have sent them
            await send_today(context.bot, deps)
        await asyncio.to_thread(_mark, deps, "morning")
    except Exception:
        logger.exception("morning message failed")
    await send_followups(context, deps)


def _followup_text(deps: BotDeps) -> tuple[str | None, list[int]]:
    tz = ZoneInfo(deps.settings.tz)
    with Session(deps.engine) as session:
        due = schedule.followups_due(session, schedule.local_now(deps.settings.tz))
        if not due:
            return None, []
        lines = [f"Follow up: {len(due)} applications have had no reply for a week."]
        lines += [
            messages.esc(f"• {job.title}, {job.company} (applied {at.astimezone(tz):%d %b})")
            for job, at in due
        ]
        lines += ["", "Update them in the dashboard Tracker when you hear back."]
        return "\n".join(lines), [job.id for job, _ in due]


def _mark_reminded(deps: BotDeps, job_ids: list[int]) -> None:
    with Session(deps.engine) as session:
        schedule.mark_reminded(session, [session.get_one(Job, i) for i in job_ids])
        session.commit()


async def send_followups(context: ContextTypes.DEFAULT_TYPE, deps: BotDeps) -> None:
    """One reminder per application, 7 days after Applied if nothing changed."""
    try:
        text, job_ids = await asyncio.to_thread(_followup_text, deps)
        if text:
            await send_to(context.bot, deps.chat_id, text)
            await asyncio.to_thread(_mark_reminded, deps, job_ids)
    except Exception:
        logger.exception("follow-up reminder failed")


def _evening_text(deps: BotDeps) -> str | None:
    with Session(deps.engine) as session:
        jobs = schedule.unanswered_today(session, schedule.local_now(deps.settings.tz).date())
        if not jobs:
            return None
        lines = [f"Reminder: {len(jobs)} of today's jobs have no action yet."]
        lines += [messages.esc(f"• {job.title}, {job.company}") for job in jobs]
        lines += ["", "Send /today to see them with their buttons."]
        return "\n".join(lines)


async def evening(context: ContextTypes.DEFAULT_TYPE) -> None:
    deps = deps_of(context)
    now = schedule.local_now(deps.settings.tz)
    if await asyncio.to_thread(_paused, deps):
        return
    last = await asyncio.to_thread(_last, deps, "evening")
    if not schedule.message_due(now, _times(deps)["evening"], last):
        return
    text = await asyncio.to_thread(_evening_text, deps)
    try:
        if text:  # only if today's jobs have no action
            await send_to(context.bot, deps.chat_id, text)
        await asyncio.to_thread(_mark, deps, "evening")
    except Exception:
        logger.exception("evening reminder failed")


def _sunday_items(deps: BotDeps) -> list[tuple[int, str, Any]]:
    with Session(deps.engine) as session:
        return [
            (job.id, *render(session, job, deps.settings.tz))
            for job in schedule.saved_jobs(session)
        ]


def _record(deps: BotDeps, sent: list[tuple[int, int]]) -> None:
    day = schedule.local_now(deps.settings.tz).date()
    with Session(deps.engine) as session:
        for job_id, message_id in sent:
            job = session.get(Job, job_id)
            if job is not None:
                delivery.record_message(session, job, day, message_id)
        session.commit()


async def sunday(context: ContextTypes.DEFAULT_TYPE) -> None:
    deps = deps_of(context)
    now = schedule.local_now(deps.settings.tz)
    if now.isoweekday() != 7 or await asyncio.to_thread(_paused, deps):
        return
    last = await asyncio.to_thread(_last, deps, "sunday")
    if not schedule.message_due(now, _times(deps)["sunday"], last):
        return
    items = await asyncio.to_thread(_sunday_items, deps)
    sent: list[tuple[int, int]] = []
    try:
        await send_to(context.bot, deps.chat_id, await asyncio.to_thread(weekly_report, deps))
        if items:
            await send_to(context.bot, deps.chat_id, f"Sunday list: {len(items)} saved jobs.")
            for job_id, text, keyboard in items:
                message = await send_to(context.bot, deps.chat_id, text, keyboard)
                sent.append((job_id, message.message_id))
        await asyncio.to_thread(_mark, deps, "sunday")
    except Exception:
        logger.exception("Sunday list failed")
    finally:
        await asyncio.to_thread(_record, deps, sent)


async def startup(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Missed-run recovery, then any message due today and not sent yet."""
    deps = deps_of(context)
    times = _times(deps)

    def missed() -> bool:
        with Session(deps.engine) as session:
            return schedule.nightly_missed(
                session, schedule.local_now(deps.settings.tz), times["nightly"]
            )

    if await asyncio.to_thread(missed):
        logger.info("nightly run was missed; running now")
        await nightly(context)
    for job in (morning, evening, sunday):
        await job(context)


def register(app: Application) -> None:
    deps: BotDeps = app.bot_data["deps"]
    queue = app.job_queue
    if queue is None:
        raise RuntimeError("install python-telegram-bot[job-queue]")
    schedule_daily(app, _times(deps))
    queue.run_once(startup, STARTUP_DELAY_SECONDS, name="startup")
    queue.run_repeating(reschedule, RESCHEDULE_CHECK_SECONDS, name="reschedule")
    queue.run_repeating(run_now, RUN_NOW_CHECK_SECONDS, first=RUN_NOW_CHECK_SECONDS, name="run_now")


def schedule_daily(app: Application, times: dict[str, time]) -> None:
    queue = app.job_queue
    assert queue is not None  # noqa: S101  (checked in register)
    deps: BotDeps = app.bot_data["deps"]
    for name in ("nightly", "morning", "evening", "sunday"):
        for job in queue.get_jobs_by_name(name):
            job.schedule_removal()
    tz = ZoneInfo(deps.settings.tz)
    daily: list[tuple[str, Callable[[ContextTypes.DEFAULT_TYPE], Awaitable[None]]]] = [
        ("nightly", nightly),
        ("morning", morning),
        ("evening", evening),
    ]
    for name, callback in daily:
        queue.run_daily(callback, times[name].replace(tzinfo=tz), name=name)
    queue.run_daily(sunday, times["sunday"].replace(tzinfo=tz), days=(SUNDAY,), name="sunday")
    app.bot_data["times"] = times


async def reschedule(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pick up schedule times changed in the dashboard, without a restart."""
    deps = deps_of(context)
    times = await asyncio.to_thread(_times, deps)
    if times != context.application.bot_data.get("times"):
        logger.info("schedule times changed; rescheduling: %s", deps.profile.schedule)
        schedule_daily(context.application, times)
