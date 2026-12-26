"""Telegram message text and buttons. Pure functions; bot.py turns them into API objects.

All job text is escaped (HTML parse mode). Callback data stays under 64 bytes.
"""

import html
from dataclasses import dataclass
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from app.models import Job, Run, Score
from app.services.delivery import SKIP_REASONS

MAX_MESSAGE = 4000  # Telegram's limit is 4096


@dataclass(frozen=True)
class Button:
    text: str
    callback: str | None = None
    url: str | None = None


Keyboard = list[list[Button]]


def esc(value: object) -> str:
    return html.escape(str(value), quote=False)


POSSIBLE_MATCH = "Possible match - paste full description for real score"


def score_label(job: Job) -> str:
    return "Full" if job.description_level == "full" else "Rough"


def points_before_cap(score: Score) -> int:
    return score.skills + score.experience + score.role + score.location


def score_text(score: Score) -> str:
    """'75 (est. 90)' when the Rough cap lowered the score, else just the score."""
    before = points_before_cap(score)
    return f"{score.total} (est. {before})" if before > score.total else str(score.total)


def years_text(job: Job) -> str:
    if job.min_exp is not None and job.max_exp is not None:
        return f"{job.min_exp}-{job.max_exp} years"
    if job.min_exp is not None:
        return f"{job.min_exp}+ years"
    return "years unknown"


STATUS_LINES = {
    "applied": "✅ Applied",
    "saved": "📌 Saved for Sunday",
    "interview": "🗓 Interview",
    "offer": "🎉 Offer",
    "rejected": "Rejected",
    "expired": "Expired",
}


def job_text(job: Job, score: Score | None, skip_reason: str | None = None) -> str:
    head = f"<b>{score_text(score)}/100</b> ({score_label(job)})" if score else "Not scored"
    lines = [
        f"{head}  <b>{esc(job.title)}</b>",
        esc(f"{job.company}, {job.location or 'location unknown'}, {years_text(job)}"),
    ]
    if score and job.description_level != "full":
        lines.insert(1, f"🔎 <b>{POSSIBLE_MATCH}</b>")
    if job.salary_text:
        lines.append(esc(f"Salary: {job.salary_text}"))
    if score:
        lines += [
            "",
            f"Match: {esc(', '.join(score.matched_skills) or 'none listed')}",
            f"Missing: {esc(', '.join(score.missing_skills) or 'none listed')}",
            f"Why: {esc(score.reason or '')}",
        ]
    if job.status == "skipped":
        lines += ["", f"Skipped: {esc(skip_reason)}" if skip_reason else "Skipped. Why?"]
    elif job.status in STATUS_LINES:
        lines += ["", STATUS_LINES[job.status]]
    elif job.description_level != "full":
        lines += ["", "<i>Reply with the full description to score it again.</i>"]
    return "\n".join(lines)[:MAX_MESSAGE]


def _open_button(job: Job) -> list[Button]:
    url = (job.url or "").strip()
    if urlparse(url).scheme in ("http", "https"):
        return [Button("Open job", url=url)]
    return []


def job_keyboard(job: Job, skip_reason: str | None = None) -> Keyboard:
    """Buttons for the job's current status, so a repeated tap shows the same thing."""
    open_row = _open_button(job)
    rows: Keyboard = []
    if job.status in ("scored", "sent"):
        rows = [
            open_row + [Button("Applied", f"a:{job.id}")],
            [Button("Skip", f"k:{job.id}"), Button("Save for Sunday", f"s:{job.id}")],
        ]
    elif job.status == "saved":
        rows = [open_row + [Button("Applied", f"a:{job.id}")]]
    elif job.status == "skipped" and skip_reason is None:
        codes = list(SKIP_REASONS)
        rows = [
            [Button(SKIP_REASONS[c].capitalize(), f"r:{job.id}:{c}") for c in codes[i : i + 3]]
            for i in range(0, len(codes), 3)
        ]
        if open_row:
            rows.append(open_row)
    elif open_row:
        rows = [open_row]
    return [row for row in rows if row]


def no_jobs_text(min_score: int) -> str:
    return f"No new jobs scored {min_score} or more today."


def run_summary(run: Run, scored: int | None = None, stopped: str | None = None) -> str:
    lines = [f"Run {run.id} finished."]
    for name, c in sorted(run.counts.items()):
        if name != "scoring":
            lines.append(esc(f"{name}: {c.get('fetched', 0)} found, {c.get('new', 0)} new"))
    summary = run.counts.get("scoring")
    if summary:
        lines.append(
            esc(
                f"Filtered out {summary.get('filtered', 0)}, scored {summary.get('scored', 0)}, "
                f"waiting {summary.get('left_new', 0)}, expired {summary.get('expired', 0)}"
            )
        )
    elif scored is not None:
        lines.append(f"Scored: {scored}")
    if stopped:
        lines.append(esc(f"Scoring stopped: {stopped}"))
    for key, message in run.errors.items():
        lines.append(esc(f"⚠️ {key}: {message}"))
    return "\n".join(lines)[:MAX_MESSAGE]


def status_text(
    counts: dict[str, int], run: Run | None, paused: bool, sent_today: int, tz: str
) -> str:
    lines = ["Paused: no scheduled runs or messages" if paused else "Running normally"]
    if run is not None:
        started = run.started_at.astimezone(ZoneInfo(tz)).strftime("%d %b %H:%M")
        state = "finished" if run.finished_at else "not finished"
        lines.append(f"Last run: {started}, {state}, {len(run.errors)} errors")
    else:
        lines.append("No runs yet")
    lines.append(f"Sent today: {sent_today}")
    if counts:
        lines.append("Jobs: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return esc("\n".join(lines))
