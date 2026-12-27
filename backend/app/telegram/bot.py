"""Telegram bot (long polling). See TDD section 10.

- Responds only to TELEGRAM_CHAT_ID; everyone else is ignored.
- Buttons: Open job, Applied, Skip (then a reason), Save for Sunday.
- A reply of more than 200 characters to a job message is its full description.
- Commands: /today, /run, /status, /report, /pause, /resume.

Handlers are thin: the database and AI work runs in a thread (asyncio.to_thread)
using the sync services, so the bot keeps answering while it runs.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.collect import RunLocked
from app.config import Settings
from app.llm.client import AllProvidersFailed, build_client
from app.models import Delivery, Job, JobSource, Run
from app.profile import Profile
from app.services import delivery, report
from app.services.scoring import MIN_PASTED_CHARS, ScoreRunResult, rescore_from_text
from app.services.settings import load_effective
from app.telegram import messages
from app.telegram.messages import Keyboard

logger = logging.getLogger(__name__)

PROFILE_TTL_SECONDS = 30
TIMEOUT = 30.0  # this network can take ~15 s to connect to Telegram
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)
HELP = (
    "/today  today's best jobs\n"
    "/run  collect and score now\n"
    "/status  last run and job counts\n"
    "/report  applications, HR calls and interviews so far\n"
    "/pause  stop scheduled runs and messages\n"
    "/resume  start them again\n\n"
    "Reply to a job message with its full description to score it again."
)


@dataclass
class BotDeps:
    settings: Settings
    base_profile: Profile  # profile.yaml; dashboard edits are applied on top
    engine: Engine
    http: httpx.Client  # for AI calls
    run_job: Callable[[], tuple[Run, ScoreRunResult]]  # collect and score (collect.run_all)
    run_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _cached: tuple[float, Profile] | None = field(default=None, repr=False)

    @property
    def profile(self) -> Profile:
        """Effective settings, re-read at most every 30 s so dashboard edits apply."""
        now = time.monotonic()
        if self._cached is None or now - self._cached[0] > PROFILE_TTL_SECONDS:
            self._cached = (now, load_effective(self.engine, self.base_profile))
        return self._cached[1]

    @property
    def chat_id(self) -> int:
        return int(self.settings.telegram_chat_id or 0)


def markup(keyboard: Keyboard) -> InlineKeyboardMarkup | None:
    if not keyboard:
        return None
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(b.text, url=b.url)
                if b.url
                else InlineKeyboardButton(b.text, callback_data=b.callback)
                for b in row
            ]
            for row in keyboard
        ]
    )


def is_owner(update: Update, chat_id: int) -> bool:
    chat = update.effective_chat
    return chat is not None and chat_id != 0 and chat.id == chat_id


def deps_of(context: ContextTypes.DEFAULT_TYPE) -> BotDeps:
    return context.application.bot_data["deps"]


def render(session: Session, job: Job, tz: str = "Asia/Kolkata") -> tuple[str, Keyboard]:
    score = delivery.latest_score(session, job.id)
    reason = delivery.skip_reason(session, job.id) if job.status == "skipped" else None
    sources = list(
        dict.fromkeys(
            session.scalars(select(JobSource.source).where(JobSource.job_id == job.id)).all()
        )
    )
    text = messages.job_text(job, score, reason, sources, tz)
    return text, messages.job_keyboard(job, reason)


# ------------------------------------------------------------ sync work


def weekly_report(deps: BotDeps) -> str:
    """STRATEGY section 8: sent on Sundays, and on /report."""
    now = datetime.now(UTC)
    with Session(deps.engine) as session:
        return report.text(report.build(session, now), now, deps.settings.tz)


def prepare_today(deps: BotDeps) -> list[tuple[int, str, Keyboard]]:
    with Session(deps.engine) as session:
        jobs = delivery.pick_daily(session, deps.profile.scoring.min_score)
        return [(job.id, *render(session, job, deps.settings.tz)) for job in jobs]


def record_sent(deps: BotDeps, sent: list[tuple[int, int]]) -> None:
    day = delivery.today(deps.settings.tz)
    with Session(deps.engine) as session:
        for job_id, message_id in sent:
            job = session.get_one(Job, job_id)
            delivery.mark_sent(session, job, day, message_id)
        session.commit()


def handle_button(deps: BotDeps, data: str) -> tuple[str, str | None, Keyboard]:
    """Returns (popup notice, new message text or None, keyboard)."""
    callback = delivery.parse_callback(data)
    if callback is None:
        return "Unknown button", None, []
    with Session(deps.engine) as session:
        result = delivery.apply_action(session, callback)
        session.commit()
        if result.job is None:
            return result.notice, None, []
        text, keyboard = render(session, result.job, deps.settings.tz)
        return result.notice, text, keyboard


def handle_reply(deps: BotDeps, message_id: int, text: str) -> tuple[str, str | None, Keyboard]:
    """Returns (answer, new job message text or None, keyboard)."""
    with Session(deps.engine) as session:
        job = delivery.job_for_message(session, message_id)
        if job is None:
            return "That message is not a job from this bot.", None, []
        if len(text) <= MIN_PASTED_CHARS:
            return (
                f"To score again, reply with the full description "
                f"(more than {MIN_PASTED_CHARS} characters).",
                None,
                [],
            )
        client = build_client(deps.settings, deps.http, deps.profile.scoring.delay_seconds)
        if client is None:
            return "No AI provider is configured.", None, []
        try:
            result = rescore_from_text(session, job, text, deps.profile, client)
            session.commit()
        except AllProvidersFailed:
            session.rollback()
            return "Could not score it now (AI providers failed). Try again later.", None, []
        answer = f"New score: {result.score.total}/100 (Full)."
        if result.warning:
            answer += f"\nNote: the full text fails a filter rule: {result.warning}."
        new_text, keyboard = render(session, job, deps.settings.tz)
        return messages.esc(answer), new_text, keyboard


def handle_pause(deps: BotDeps, paused: bool) -> str:
    with Session(deps.engine) as session:
        changed = delivery.set_paused(session, paused)
        session.commit()
    if paused:
        return (
            "Paused. Scheduled runs and messages stop until /resume."
            if changed
            else ("Already paused.")
        )
    return "Resumed." if changed else "Already running."


def handle_status(deps: BotDeps) -> str:
    day = delivery.today(deps.settings.tz)
    with Session(deps.engine) as session:
        sent_today = session.scalar(
            select(func.count()).select_from(Delivery).where(Delivery.sent_on == day)
        )
        return messages.status_text(
            delivery.status_counts(session),
            delivery.last_run(session),
            delivery.is_paused(session),
            int(sent_today or 0),
            deps.settings.tz,
        )


# ------------------------------------------------------------- handlers


async def send(update: Update, text: str, keyboard: Keyboard | None = None) -> Any:
    chat = update.effective_chat
    if chat is None:
        return None
    return await chat.send_message(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=markup(keyboard or []),
        link_preview_options=NO_PREVIEW,
    )


async def send_to(bot: Any, chat_id: int, text: str, keyboard: Keyboard | None = None) -> Any:
    return await bot.send_message(
        chat_id,
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=markup(keyboard or []),
        link_preview_options=NO_PREVIEW,
    )


async def send_today(bot: Any, deps: BotDeps) -> int:
    """Send today's best jobs (or one 'no jobs' message). Returns how many jobs were sent."""
    prepared = await asyncio.to_thread(prepare_today, deps)
    if not prepared:
        await send_to(bot, deps.chat_id, messages.no_jobs_text(deps.profile.scoring.min_score))
        return 0
    sent: list[tuple[int, int]] = []
    try:
        for job_id, text, keyboard in prepared:
            message = await send_to(bot, deps.chat_id, text, keyboard)
            sent.append((job_id, message.message_id))
    finally:
        await asyncio.to_thread(record_sent, deps, sent)
    return len(sent)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send(update, messages.esc(HELP))


async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send_today(context.bot, deps_of(context))


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send(update, await asyncio.to_thread(handle_status, deps_of(context)))


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send(update, await asyncio.to_thread(weekly_report, deps_of(context)))


async def cmd_pause(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send(update, await asyncio.to_thread(handle_pause, deps_of(context), True))


async def cmd_resume(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send(update, await asyncio.to_thread(handle_pause, deps_of(context), False))


async def cmd_run(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    deps = deps_of(context)
    if deps.run_lock.locked():
        await send(update, "A run is already going.")
        return
    async with deps.run_lock:
        await send(update, "Collecting and scoring. This can take several minutes.")
        try:
            run, _ = await asyncio.to_thread(deps.run_job)
            summary = messages.run_summary(run)
        except RunLocked:
            summary = "Another run (probably the nightly one) is going. Try again later."
        except Exception as exc:  # report, never crash the bot
            logger.exception("manual run failed")
            summary = messages.esc(f"Run failed: {type(exc).__name__}")
        await send(update, summary + "\n\nSend /today to see the best jobs.")


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    deps = deps_of(context)
    if query is None or not is_owner(update, deps.chat_id):
        return  # ignore everyone else
    notice, text, keyboard = await asyncio.to_thread(handle_button, deps, query.data or "")
    await query.answer(notice)
    if text is not None:
        try:
            await query.edit_message_text(
                text,
                parse_mode=ParseMode.HTML,
                reply_markup=markup(keyboard),
                link_preview_options=NO_PREVIEW,
            )
        except BadRequest as exc:  # a double tap leaves the message unchanged
            if "not modified" not in str(exc).lower():
                raise


async def on_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None or message.reply_to_message is None:
        return
    deps = deps_of(context)
    original = message.reply_to_message
    await context.bot.send_chat_action(original.chat_id, "typing")
    answer, text, keyboard = await asyncio.to_thread(
        handle_reply, deps, original.message_id, message.text or ""
    )
    await message.reply_text(answer, parse_mode=ParseMode.HTML)
    if text is not None:
        try:
            await context.bot.edit_message_text(
                text,
                chat_id=original.chat_id,
                message_id=original.message_id,
                parse_mode=ParseMode.HTML,
                reply_markup=markup(keyboard),
                link_preview_options=NO_PREVIEW,
            )
        except BadRequest as exc:
            if "not modified" not in str(exc).lower():
                raise


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Only the error type: messages from the HTTP layer can contain the bot token URL.
    error = context.error
    level = logging.WARNING if isinstance(error, TelegramError) else logging.ERROR
    logger.log(level, "telegram handler error: %s", type(error).__name__)


def build_application(deps: BotDeps) -> Application:
    token = deps.settings.telegram_bot_token
    if token is None or not deps.chat_id:
        raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set")
    app = (
        Application.builder()
        .token(token.get_secret_value())
        .connect_timeout(TIMEOUT)
        .read_timeout(TIMEOUT)
        .write_timeout(TIMEOUT)
        .pool_timeout(TIMEOUT)
        .get_updates_connect_timeout(TIMEOUT)
        .get_updates_read_timeout(TIMEOUT + 10)
        .build()
    )
    app.bot_data["deps"] = deps
    owner = filters.Chat(chat_id=deps.chat_id)
    for name, handler in (
        ("start", cmd_help),
        ("help", cmd_help),
        ("today", cmd_today),
        ("run", cmd_run),
        ("status", cmd_status),
        ("report", cmd_report),
        ("pause", cmd_pause),
        ("resume", cmd_resume),
    ):
        app.add_handler(CommandHandler(name, handler, filters=owner))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(
        MessageHandler(owner & filters.REPLY & filters.TEXT & ~filters.COMMAND, on_reply)
    )
    app.add_error_handler(on_error)
    return app
