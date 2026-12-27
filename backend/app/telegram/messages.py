"""Telegram message text and buttons. Pure functions; bot.py turns them into API objects.

All job text is escaped (HTML parse mode). Callback data stays under 64 bytes.
"""

import html
from dataclasses import dataclass
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from app.models import Job, Run, Score
from app.services import present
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
    if score.estimate is not None:
        return score.estimate
    return score.skills + score.experience + score.role + score.location  # score-v3 and older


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
    "hr_call": "📞 HR call",
    "interview": "🗓 Interview",
    "offer": "🎉 Offer",
    "rejected": "Rejected",
    "no_response": "No response yet",
    "expired": "Expired",
}


VERDICT_WORDS = {"strong": "Strong match", "check": "Check first", "weak": "Weak"}


def posted_text(job: Job, tz: str) -> str:
    if job.posted_at is None:
        return "Posting date unknown"
    return "Posted " + job.posted_at.astimezone(ZoneInfo(tz)).strftime("%d %b").lstrip("0")


def _skills(matched: list[str], missing: list[str]) -> str:
    has = ", ".join(matched) or "none"
    lacks = ", ".join(missing) or "none"
    return esc(f"has {has}; missing {lacks}")


def link_line(job: Job) -> str | None:
    url = (job.url or "").strip()
    if urlparse(url).scheme not in ("http", "https"):
        return None
    return f'<a href="{html.escape(url, quote=True)}">Open the original posting</a>'


def score_lines(score: Score) -> list[str]:
    """STRATEGY section 5, items 1, 2, 3, 5 and 6. Matched skills come only from the
    profile check (score-v4 and newer); older scores list just what is missing."""
    card = present.card_score(score)
    if score.technical is None:  # score-v3 and older: the AI's own lists
        lines = [f"Missing: {esc(', '.join(score.missing_skills) or 'none listed')}"]
    else:
        must, nice = card["must_have"], card["nice_to_have"]
        lines = [
            f"<b>Technical {score.technical}/60 · Screening {score.screening}/40</b>",
            f"Must-have: {_skills(must['matched'], must['missing'])}",
            f"Nice to have: {_skills(nice['matched'], nice['missing'])}",
        ]
    risks = card["risks"]
    lines.append(f"Risks: {esc(', '.join(risks))}" if risks else "Risks: none known")
    lines.append(f"Why apply: {esc(score.reason or '')}")
    return lines


def job_text(
    job: Job,
    score: Score | None,
    skip_reason: str | None = None,
    sources: list[str] | None = None,
    tz: str = "Asia/Kolkata",
) -> str:
    head = f"<b>{score_text(score)}/100</b> ({score_label(job)})" if score else "Not scored"
    if score:
        head += f" · {VERDICT_WORDS[present.verdict(job.description_level, score)]}"
    route = present.apply_route(job.apply_type, sources or [])
    lines = [
        f"{head}  <b>{esc(job.title)}</b>",
        esc(f"{job.company}, {job.location or 'location unknown'}, {years_text(job)}"),
        esc(f"{posted_text(job, tz)} · {route}"),
    ]
    if score and job.description_level != "full":
        lines.insert(1, f"🔎 <b>{POSSIBLE_MATCH}</b>")
    if job.salary_text:
        lines.append(esc(f"Salary: {job.salary_text}"))
    if score:
        lines += ["", *score_lines(score)]
    link = link_line(job)
    if link:
        lines += ["", link]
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


# What can happen next after applying; codes are delivery.ACTIONS.
OUTCOME_BUTTONS: dict[str, list[tuple[str, str]]] = {
    "applied": [("h", "HR call"), ("i", "Interview"), ("x", "Rejected"), ("n", "No response")],
    "hr_call": [("i", "Interview"), ("x", "Rejected")],
    "interview": [("o", "Offer"), ("x", "Rejected")],
    "no_response": [("h", "HR call"), ("i", "Interview"), ("x", "Rejected")],
}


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
    elif job.status in OUTCOME_BUTTONS:
        rows = [
            [Button(label, f"{code}:{job.id}") for code, label in OUTCOME_BUTTONS[job.status]],
            open_row,
        ]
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
    notes = run.notes or {}
    for name, c in sorted(run.counts.items()):
        if name != "scoring":
            line = f"{name}: {c.get('fetched', 0)} found, {c.get('new', 0)} new"
            if notes.get(name):
                line += f" ({notes[name]})"
            lines.append(esc(line))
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
