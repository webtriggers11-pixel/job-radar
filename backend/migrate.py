"""Migration CLI.

python migrate.py generate <name>   create a SQL file from model changes
python migrate.py apply             apply pending migrations
python migrate.py apply --dry-run   list what would be applied
python migrate.py status            show applied and pending migrations
"""

import argparse
import logging
import sys

from migrations.migration_manager import default_manager


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="migrate.py")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate")
    gen.add_argument("name")
    apply = sub.add_parser("apply")
    apply.add_argument("--dry-run", action="store_true")
    sub.add_parser("status")
    args = parser.parse_args(argv)

    manager = default_manager()
    if args.command == "generate":
        manager.generate_migration(args.name)
    elif args.command == "apply":
        manager.apply_migrations(dry_run=args.dry_run)
    else:
        status = manager.get_migration_status()
        print(f"Applied: {status['applied_count']}  Pending: {status['pending_count']}")
        for name, applied_at in status["applied_migrations"].items():
            print(f"  [x] {name}   ({applied_at:%Y-%m-%d %H:%M})")
        for name in status["pending_migrations"]:
            print(f"  [ ] {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
