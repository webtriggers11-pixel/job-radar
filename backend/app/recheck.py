"""Run the filter rules again on jobs that are already scored or sent.

Use once after new filter rules are added (STRATEGY.md sections 3 and 10).

python -m app.recheck           show what would move to Rejected; nothing is saved
python -m app.recheck --apply   move them; each can be restored from the Rejected page
"""

import argparse
import sys
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.db import get_engine
from app.profile import load_profile
from app.services.scoring import RecheckResult, recheck_open_jobs
from app.services.settings import load_effective


def summary(result: RecheckResult, applied: bool) -> str:
    verb = "Moved to Rejected" if applied else "Would move to Rejected"
    lines = [f"Checked {result.checked} scored or sent jobs."]
    lines.append(f"{verb}: {sum(result.rejected.values())}")
    for reason, count in result.rejected.most_common():
        lines.append(f"  {count:>3}  {reason}")
    lines.append(f"High pay notes added: {result.notes}")
    if result.examples:
        lines.append("")
        for reason, title, company in sorted(result.examples):
            lines.append(f"  {reason[:45]:<45}  {title[:50]} ({company[:30]})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.recheck", description=__doc__)
    parser.add_argument("--apply", action="store_true", help="save the changes")
    args = parser.parse_args(argv)
    engine = get_engine()
    profile = load_effective(engine, load_profile())
    with Session(engine) as session:
        result = recheck_open_jobs(session, profile, datetime.now(UTC))
        if args.apply:
            session.commit()
        else:
            session.rollback()
    print(summary(result, args.apply))
    return 0


if __name__ == "__main__":
    sys.exit(main())
