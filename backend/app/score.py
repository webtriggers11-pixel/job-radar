"""Filter and score jobs once.

python -m app.score              filter new jobs, score up to scoring.max_jobs_per_run
python -m app.score --limit 5    score at most 5
python -m app.score --dry-run    filter only and show the reasons; nothing is saved, no AI
python -m app.score --review     score up to 20, then write the newest 20 scores to
                                 backend/private/review_<date>.md for you to check
python -m app.score --rescore 20 score the 20 newest scored jobs again (after a prompt
                                 change); old scores are kept
"""

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.llm.client import AllProvidersFailed, build_client
from app.models import Job, Score
from app.profile import PROFILE_PATH, Profile, load_profile
from app.services.scoring import ScoreRunResult, process_jobs, recompute_scores, score_job
from app.services.settings import load_effective
from app.sources.http import make_client

REVIEW_COUNT = 20
PRIVATE_DIR = PROFILE_PATH.parent


def latest_scores(session: Session, count: int) -> list[tuple[Score, Job]]:
    rows = session.execute(
        select(Score, Job)
        .join(Job, Job.id == Score.job_id)
        .order_by(Score.created_at.desc(), Score.id.desc())
        .limit(count * 3)
    ).all()
    seen: set[int] = set()
    out: list[tuple[Score, Job]] = []
    for score, job in rows:  # newest score per job only
        if job.id not in seen:
            seen.add(job.id)
            out.append((score, job))
    return out[:count]


def review_markdown(rows: list[tuple[Score, Job]], profile: Profile, tz: str) -> str:
    now = datetime.now(ZoneInfo(tz)).strftime("%d %b %Y %H:%M")
    lines = [
        f"# Score review, {now}",
        "",
        f"Minimum score to be sent: {profile.scoring.min_score}. For each job, mark whether "
        "you agree with the score and the reason. Target: agree with 16 of 20.",
        "",
    ]
    for n, (score, job) in enumerate(rows, 1):
        verdict = "send" if score.total >= profile.scoring.min_score else "hold"
        years = (
            f"{job.min_exp}-{job.max_exp} years"
            if job.max_exp is not None
            else f"{job.min_exp}+ years"
            if job.min_exp is not None
            else "years not stated"
        )
        lines += [
            f"## {n}. {score.total}/100 ({verdict}) {job.title}",
            "",
            f"- {job.company}, {job.location or 'location not stated'}, {years}",
            f"- Description: {job.description_level}; salary: {job.salary_text or 'not stated'}",
            f"- Points: skills {score.skills}/50, experience {score.experience}/20, "
            f"role {score.role}/20, location {score.location}/10",
            f"- Match: {', '.join(score.matched_skills) or 'none'}",
            f"- Missing: {', '.join(score.missing_skills) or 'none'}",
            f"- Why: {score.reason}",
            f"- Model: {score.model}",
            f"- Link: {job.url}",
            "- Agree? yes / no:",
            "",
        ]
    return "\n".join(lines)


def print_summary(result: ScoreRunResult, saved: bool) -> None:
    print("Filtered out:" if saved else "Would filter out:", sum(result.filtered.values()))
    for reason, n in result.filtered.most_common():
        print(f"  {n:4}  {reason}")
    print(f"Scored: {len(result.scored)}  failed: {result.failed}  still new: {result.left_new}")
    if result.stopped:
        print(f"Stopped: {result.stopped}")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # never log request URLs
    parser = argparse.ArgumentParser(prog="python -m app.score")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--rescore", type=int, metavar="N")
    parser.add_argument(
        "--recompute", action="store_true",
        help="apply current location points and Rough cap to stored scores (no AI calls)",
    )  # fmt: skip
    args = parser.parse_args(argv)

    settings = get_settings()
    profile = load_effective(get_engine(), load_profile())
    limit = args.limit if args.limit is not None else (REVIEW_COUNT if args.review else None)
    with make_client() as http, Session(get_engine()) as session:
        if args.recompute:
            done = recompute_scores(session, profile)
            session.commit()
            print(f"Checked {done.checked} scores, changed {done.changed}.")
            return 0
        if args.dry_run:
            result = process_jobs(session, profile, None, limit=0, commit=False)
            session.rollback()
            print_summary(result, saved=False)
            return 0
        client = build_client(settings, http, profile.scoring.delay_seconds)
        if args.rescore:
            if client is None:
                print("No AI provider configured")
                return 1
            done = 0
            for _, job in latest_scores(session, args.rescore):
                try:
                    score_job(session, job, profile, client)
                    session.commit()
                    done += 1
                except AllProvidersFailed as exc:
                    session.rollback()
                    print(f"  job {job.id} not rescored: {exc}")
            print(f"Rescored: {done}")
        else:
            result = process_jobs(session, profile, client, limit=limit)
            print_summary(result, saved=True)
        if args.review:
            rows = latest_scores(session, REVIEW_COUNT)
            date = datetime.now(ZoneInfo(settings.tz)).strftime("%Y%m%d")
            path: Path = PRIVATE_DIR / f"review_{date}.md"
            path.write_text(review_markdown(rows, profile, settings.tz), encoding="utf-8")
            print(f"Review of {len(rows)} jobs written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
