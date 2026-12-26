"""Fill a separate demo schema with sample jobs, to try the dashboard locally.

Never touches the real tables: everything goes into the schema `jobradar_demo`.

    python -m scripts.demo_db            create or reset the demo schema
    python -m scripts.demo_db --drop     remove it

Then run the API against it (local http only; test password below):

    DATABASE_SCHEMA=jobradar_demo COOKIE_SECURE=false \
    DASHBOARD_PASSWORD_HASH=<printed hash> SESSION_SECRET=demo-only \
    venv/Scripts/python -m uvicorn app.main:app --port 9001

Test password for the demo only: demo-local-only
"""

import argparse
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.api.security import hash_password
from app.config import get_settings
from app.db import Base, make_engine
from app.models import Event, Job, JobSource, Run, Score
from migrations.config import MIGRATIONS_DIR
from migrations.migration_manager import MigrationManager

SCHEMA = "jobradar_demo"
DEMO_PASSWORD = "demo-local-only"  # noqa: S105  (local demo only, not a secret)
NOW = datetime.now(UTC)


Skills = tuple[list[str], list[str]]


def _score(
    job: Job,
    total: int,
    tech: int,
    screen: int,
    est: int,
    must: Skills,
    nice: Skills,
    risks: list[str],
    reason: str,
    parts: dict[str, int],
) -> Score:
    return Score(
        job_id=job.id, total=total, technical=tech, screening=screen, estimate=est,
        skills=parts["mandatory"] + parts["preferred"], experience=parts["experience"],
        role=parts["role"], location=parts["location"],
        matched_skills=must[0] + nice[0], missing_skills=must[1] + nice[1],
        details={"parts": parts, "risks": risks, "primary_language": "Python",
                 "mandatory": {"matched": must[0], "missing": must[1]},
                 "preferred": {"matched": nice[0], "missing": nice[1]}},
        reason=reason, model="demo", prompt_version="score-v6",
    )  # fmt: skip


JOBS = [
    # title, company, location, years, level, source, apply_type, posted days ago, salary,
    # (total, tech, screen, est), must, nice, risks, reason, parts
    ("Python Backend Developer", "Acme Fintech", "Pune", (2, 4), "full", "greenhouse",
     "company_site", 1, "₹8,00,000 - ₹12,00,000 a year", (86, 52, 34, 86),
     (["Python", "Django REST Framework", "PostgreSQL", "Celery"], []), (["Docker"], ["Kafka"]),
     [], "Built DRF APIs on PostgreSQL with Celery jobs, the same stack as this team.",
     {"mandatory": 35, "preferred": 5, "role": 12, "domain": 0, "experience": 15, "title": 10,
      "location": 10, "freshness": 5}),
    ("Backend Engineer (Python, FastAPI)", "Maintainly", "Mumbai", (1, 3), "full", "lever",
     "company_site", 2, None, (84, 53, 31, 84),
     (["Python", "FastAPI", "MySQL"], ["AWS"]), (["Docker", "Redis"], []),
     ["AWS required"], "Helped build an EAM work-order system in FastAPI; this is a CMMS product.",
     {"mandatory": 26, "preferred": 10, "role": 15, "domain": 5, "experience": 15, "title": 10,
      "location": 7, "freshness": 5}),
    ("Python Developer", "Remote First Labs", "Remote, India", None, "partial", "linkedin",
     "job_board", None, None, (75, 49, 35, 88),
     (["Python", "PostgreSQL", "REST APIs"], []), ([], []),
     [], "Python REST APIs on PostgreSQL match two years of SaaS backend work.",
     {"mandatory": 35, "preferred": 5, "role": 9, "domain": 0, "experience": 10, "title": 10,
      "location": 10, "freshness": 2}),
    ("Django Developer", "ShopKart", "Bengaluru", (3, 5), "partial", "hirist",
     "job_board", 5, None, (72, 42, 30, 72),
     (["Python", "Django"], ["Kubernetes"]), ([], []),
     ["asks 3+ years", "Kubernetes required"], "Django REST APIs and Celery match the role.",
     {"mandatory": 23, "preferred": 5, "role": 9, "domain": 0, "experience": 8, "title": 10,
      "location": 10, "freshness": 3}),
    ("Software Engineer - APIs", "Data Pipes", "India", (4, 6), "partial", "adzuna",
     "job_board", 9, None, (61, 38, 23, 61),
     (["Python"], ["Go", "gRPC"]), ([], []),
     ["asks 4+ years", "Go required"], "REST API work overlaps, but the team uses Go.",
     {"mandatory": 18, "preferred": 5, "role": 7, "domain": 0, "experience": 0, "title": 3,
      "location": 3, "freshness": 0}),
]  # fmt: skip


# Applications for the Tracker: title, company, source, [(status, days ago), ...]
TRACKED = [
    ("Backend Developer (Django)", "Ledgerly", "linkedin", [("applied", 2)]),
    ("Python Engineer", "Fleetwise", "hirist", [("applied", 10)]),
    ("Junior Backend Engineer", "Carely Health", "greenhouse", [("applied", 15)]),
    ("Python API Developer", "Stockroom", "naukri", [("applied", 12), ("hr_call", 5)]),
    ("Backend Engineer", "Assetra", "lever", [("applied", 20), ("hr_call", 9)]),
    ("Software Engineer, Python", "WorkOrder Cloud", "greenhouse",
     [("applied", 18), ("hr_call", 12), ("interview", 3)]),
    ("Django Developer", "Quickcart", "indeed",
     [("applied", 24), ("interview", 14), ("rejected", 10)]),
    ("Python Developer", "Infra Minds", "adzuna", [("applied", 23), ("rejected", 20)]),
    ("Backend Developer", "Tallyho", "linkedin", [("applied", 30), ("no_response", 9)]),
]  # fmt: skip


def seed_tracked(session: Session) -> None:
    for n, (title, company, source, steps) in enumerate(TRACKED, 100):
        job = Job(
            fingerprint=f"demo{n}", title=title, company=company, location="Pune",
            url=f"https://example.com/jobs/{n}", description_level="partial",
            description="Short summary from a job alert.", status=steps[-1][0],
            min_exp=1, max_exp=3, apply_type="job_board",
        )  # fmt: skip
        session.add(job)
        session.flush()
        session.add(JobSource(job_id=job.id, source=source, external_id=str(n), url=job.url))
        first = NOW - timedelta(days=steps[0][1] + 1)
        job.first_seen_at = first
        old = "sent"
        session.add(Event(job_id=job.id, type="status", created_at=first,
                          data={"from": "scored", "to": "sent"}))  # fmt: skip
        for status, days in steps:
            by = "schedule" if status == "no_response" else "dashboard"
            session.add(Event(job_id=job.id, type="status", created_at=NOW - timedelta(days=days),
                              data={"from": old, "to": status, "by": by}))  # fmt: skip
            old = status


# Turned down by the filters: title, company, location, reason
FILTERED = [
    ("Senior Python Developer", "Bigbank Tech", "Pune", "senior title: senior"),
    ("Python Developer", "Old Posting Co", "Mumbai", "older than 14 days"),
    ("Backend Engineer", "Scaleup", "Pune", "needs 5+ years"),
    ("Lead Backend Engineer", "Platformly", "Mumbai", "senior title: lead"),
    ("Backend Developer (Node.js)", "JS House", "Thane", "wrong primary language: Node.js"),
    ("Python Developer", "Northside", "Gurgaon, Haryana", "location: Gurgaon, Haryana"),
    ("Work From Home Data Entry", "Quick Money", "Remote", "scam: asks for a fee"),
    ("Java Developer", "Enterprise Ltd", "Pune", "title_keyword"),
]  # fmt: skip


def seed_filtered(session: Session) -> None:
    for n, (title, company, location, reason) in enumerate(FILTERED, 200):
        job = Job(
            fingerprint=f"demo{n}", title=title, company=company, location=location,
            url=f"https://example.com/jobs/{n}", description_level="partial",
            description="Short summary from a job alert.", status="filtered_out",
            reject_reason=reason, first_seen_at=NOW - timedelta(days=n - 199),
        )  # fmt: skip
        session.add(job)
        session.flush()
        session.add(JobSource(job_id=job.id, source="linkedin", external_id=str(n), url=job.url))
        data = {"from": "new", "to": "filtered_out", "reason": reason}
        session.add(Event(job_id=job.id, type="status", data=data))


def seed(session: Session) -> None:
    seed_tracked(session)
    seed_filtered(session)
    for n, row in enumerate(JOBS, 1):
        (title, company, location, years, level, source, apply_type, days, salary,
         nums, must, nice, risks, reason, parts) = row  # fmt: skip
        job = Job(
            fingerprint=f"demo{n}", title=title, company=company, location=location,
            url=f"https://example.com/jobs/{n}", description_level=level,
            description="Sample job description for the demo. " * 20 if level == "full" else
            "Short summary from a job alert.",
            min_exp=years[0] if years else None, max_exp=years[1] if years else None,
            salary_text=salary, apply_type=apply_type, status="sent",
            posted_at=NOW - timedelta(days=days) if days is not None else None,
        )  # fmt: skip
        session.add(job)
        session.flush()
        session.add(JobSource(job_id=job.id, source=source, external_id=str(n), url=job.url))
        session.add(_score(job, *nums, must, nice, risks, reason, parts))
        session.add(Event(job_id=job.id, type="status", data={"from": "new", "to": "scored"}))
        session.add(Event(job_id=job.id, type="status", data={"from": "scored", "to": "sent"}))
    session.add(
        Run(started_at=NOW.replace(hour=20, minute=30) - timedelta(days=1),
            finished_at=NOW.replace(hour=20, minute=41) - timedelta(days=1),
            counts={"gmail": {"fetched": 28, "new": 12}, "adzuna": {"fetched": 77, "new": 20},
                    "greenhouse": {"fetched": 335, "new": 2}, "lever": {"fetched": 95, "new": 1},
                    "scoring": {"scored": 17, "filtered": 31, "failed": 0, "left_new": 0}},
            errors={"adzuna": "stopped at 50 requests (max_requests)"})
    )  # fmt: skip
    session.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.demo_db")
    parser.add_argument("--drop", action="store_true")
    args = parser.parse_args(argv)
    admin = make_engine(get_settings().database_url)
    with admin.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        if not args.drop:
            conn.execute(text(f"CREATE SCHEMA {SCHEMA}"))
    if args.drop:
        print(f"Dropped {SCHEMA}")
        return 0
    engine = make_engine(get_settings().database_url, search_path=SCHEMA)
    MigrationManager(engine, Base.metadata, MIGRATIONS_DIR).apply_migrations()
    with Session(engine) as session:
        seed(session)
    print(f"Demo schema {SCHEMA} ready with {len(JOBS)} jobs.")
    print(f"DASHBOARD_PASSWORD_HASH={hash_password(DEMO_PASSWORD)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
