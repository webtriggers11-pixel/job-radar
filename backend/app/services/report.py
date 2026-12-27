"""Weekly report and suggestions (STRATEGY section 8).

Counts every application so far, grouped by source, title group and score band:
applications, HR calls, interviews and response rate. A reply is an HR call,
interview or offer (as on the dashboard); changes that were undone do not count.

Suggestions start after SUGGEST_AFTER applications. They are only text for the
user: nothing is ever changed automatically.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Event, Job, JobSource, Score
from app.services import delivery, fit, rules

SUGGEST_AFTER = 15
QUIET_SOURCE_APPLICATIONS = 8  # 0 calls from this many: suggest lowering the source
TRACKED = ("applied", "hr_call", "interview", "offer", "rejected", "no_response")
REPLIED = ("hr_call", "interview", "offer")
INTERVIEWED = ("interview", "offer")

SOURCE_NAMES = {
    "linkedin": "LinkedIn", "naukri": "Naukri", "indeed": "Indeed", "hirist": "Hirist",
    "adzuna": "Adzuna", "jooble": "Jooble", "greenhouse": "Careers pages",
    "lever": "Careers pages", "ashby": "Careers pages", "workable": "Careers pages",
    "smartrecruiters": "Careers pages", "pasted": "Pasted by you",
}  # fmt: skip
BANDS = ("80+", "70-79", "65-69", "under 65", "not scored")


@dataclass
class Tally:
    applications: int = 0
    hr_calls: int = 0
    interviews: int = 0

    @property
    def percent(self) -> int:
        return round(100 * self.hr_calls / self.applications) if self.applications else 0

    def line(self, name: str) -> str:
        return (
            f"{name}: {self.applications} applied · {self.hr_calls} HR "
            f"{'call' if self.hr_calls == 1 else 'calls'} · {self.interviews} "
            f"{'interview' if self.interviews == 1 else 'interviews'} · {self.percent}%"
        )


@dataclass
class Report:
    total: Tally = field(default_factory=Tally)
    week: Tally = field(default_factory=Tally)
    by_source: dict[str, Tally] = field(default_factory=dict)
    by_title: dict[str, Tally] = field(default_factory=dict)
    by_band: dict[str, Tally] = field(default_factory=dict)
    skip_reasons: Counter[str] = field(default_factory=Counter)
    suggestions: list[str] = field(default_factory=list)


def title_group(title: str) -> str:
    text = fit.normalise(title)
    has = lambda words: any(rules._has(text, w) for w in words)  # noqa: E731
    if has(fit.FDE_WORDS):
        return "Forward Deployed"
    if has(("ai engineer", "genai", "gen ai", "llm", "ml engineer", "ai")):
        return "AI / GenAI"
    if has(("full stack", "fullstack")):
        return "Full stack"
    if has(fit.LANGUAGE_WORDS) or has(fit.BACKEND_WORDS) or has(fit.ROLE_WORDS):
        return "Developer"
    return "Other"


def score_band(level: str | None, total: int | None, estimate: int | None) -> str:
    """The score the job was judged by: the estimate for Rough jobs."""
    if total is None:
        return "not scored"
    best = total if level == "full" else max(total, estimate or 0)
    if best >= 80:
        return "80+"
    if best >= 70:
        return "70-79"
    return "65-69" if best >= 65 else "under 65"


def _reached(events: list[Event], statuses: tuple[str, ...]) -> set[int]:
    """Jobs moved into one of `statuses` at least once, less moves that were undone."""
    net: Counter[int] = Counter()
    for event in events:
        if event.data.get("undo"):
            net[event.job_id] -= event.data.get("from") in statuses
        else:
            net[event.job_id] += event.data.get("to") in statuses
    return {job_id for job_id, n in net.items() if n > 0}


def _applied_at(events: list[Event]) -> dict[int, datetime]:
    out: dict[int, datetime] = {}
    for event in events:
        if event.data.get("to") == "applied" and not event.data.get("undo"):
            out[event.job_id] = min(out.get(event.job_id, event.created_at), event.created_at)
    return out


def build(session: Session, now: datetime) -> Report:
    report = Report()
    jobs = list(session.scalars(select(Job).where(Job.status.in_(TRACKED))))
    ids = [j.id for j in jobs]
    events = list(
        session.scalars(
            select(Event).where(Event.job_id.in_(ids), Event.type == "status").order_by(Event.id)
        )
    )
    applied_at = _applied_at(events)
    jobs = [j for j in jobs if j.id in applied_at]  # set by hand, or by an undone Applied
    called = _reached(events, REPLIED)
    interviewed = _reached(events, INTERVIEWED)
    sources = _first_sources(session, ids)
    scores = _latest_scores(session, ids)
    week_start = now - timedelta(days=7)
    for job in jobs:
        hr = job.status in REPLIED or job.id in called
        interview = job.status in INTERVIEWED or job.id in interviewed
        score = scores.get(job.id)
        groups = [
            report.total,
            report.by_source.setdefault(
                SOURCE_NAMES.get(sources.get(job.id, ""), "Other"), Tally()
            ),
            report.by_title.setdefault(title_group(job.title), Tally()),
            report.by_band.setdefault(
                score_band(
                    job.description_level,
                    score.total if score else None,
                    score.estimate if score else None,
                ),
                Tally(),
            ),
        ]
        if applied_at[job.id] >= week_start:
            groups.append(report.week)
        for tally in groups:
            tally.applications += 1
            tally.hr_calls += hr
            tally.interviews += interview
    report.skip_reasons = _skip_reasons(session)
    report.suggestions = suggestions(report)
    return report


def _first_sources(session: Session, ids: list[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    rows = session.execute(
        select(JobSource.job_id, JobSource.source)
        .where(JobSource.job_id.in_(ids))
        .order_by(JobSource.id)
    )
    for job_id, source in rows:
        out.setdefault(job_id, source)
    return out


def _latest_scores(session: Session, ids: list[int]) -> dict[int, Score]:
    rows = session.scalars(
        select(Score)
        .where(Score.job_id.in_(ids))
        .distinct(Score.job_id)
        .order_by(Score.job_id, Score.created_at.desc(), Score.id.desc())
    )
    return {s.job_id: s for s in rows}


def _skip_reasons(session: Session) -> Counter[str]:
    """The latest reason the user gave for each skipped job."""
    latest: dict[int, str] = {}
    for event in session.scalars(
        select(Event).where(Event.type == "skip_reason").order_by(Event.id)
    ):
        latest[event.job_id] = str(event.data.get("reason", ""))
    return Counter(latest.values())


def suggestions(report: Report) -> list[str]:
    """STRATEGY section 8. Only after SUGGEST_AFTER applications; never applied."""
    if report.total.applications < SUGGEST_AFTER:
        return []
    out = []
    for name, tally in sorted(report.by_source.items()):
        if tally.applications >= QUIET_SOURCE_APPLICATIONS and tally.hr_calls == 0:
            out.append(
                f"{name}: no HR calls from {tally.applications} applications. "
                "Consider giving its jobs less of your time."
            )
    top = report.by_band.get("80+", Tally())
    lower = report.total.applications - top.applications
    if report.total.hr_calls and top.hr_calls == report.total.hr_calls and lower:
        out.append(
            f"All {report.total.hr_calls} HR calls came from jobs scored 80+, none from "
            f"the other {lower} applications. Consider raising the minimum score to 80."
        )
    skipped = sum(report.skip_reasons.values())
    experience = report.skip_reasons.get(delivery.SKIP_REASONS["exp"], 0)
    if skipped and experience * 2 > skipped:
        out.append(
            f"{experience} of your {skipped} skips were for experience. Consider "
            "showing only jobs that ask for 2 years or less."
        )
    return out


def text(report: Report, now: datetime, tz: str) -> str:
    local = now.astimezone(ZoneInfo(tz))
    start = (local - timedelta(days=6)).strftime("%d %b").lstrip("0")
    end = local.strftime("%d %b").lstrip("0")
    week, total = report.week, report.total
    lines = [
        f"📊 Weekly report ({start} - {end})",
        f"This week: {week.applications} applied, {week.hr_calls} HR "
        f"{'call' if week.hr_calls == 1 else 'calls'}, {week.interviews} "
        f"{'interview' if week.interviews == 1 else 'interviews'}.",
    ]
    if not total.applications:
        lines.append("No applications yet. Mark jobs as applied to see what works.")
        return "\n".join(lines)
    lines.append(total.line("All applications so far"))
    for title, groups, order in (
        ("By source", report.by_source, None),
        ("By job title", report.by_title, None),
        ("By score", report.by_band, BANDS),
    ):
        names = [n for n in order if n in groups] if order else sorted(groups)
        lines += ["", f"<b>{title}</b>", *(groups[n].line(n) for n in names)]
    lines.append("")
    if report.suggestions:
        lines.append("<b>Suggestions</b> (nothing is changed unless you change it)")
        lines += [f"• {s}" for s in report.suggestions]
    elif total.applications < SUGGEST_AFTER:
        lines.append(
            f"Suggestions start after {SUGGEST_AFTER} applications ({total.applications} so far)."
        )
    else:
        lines.append("No suggestions this week.")
    return "\n".join(lines)
