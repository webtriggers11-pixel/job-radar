"""Set the dashboard password.

python -m scripts.hash_password              # print the two .env lines
python -m scripts.hash_password --write ../.env   # put them into .env directly

Asks for the password (not shown, not saved). With --write, DASHBOARD_PASSWORD_HASH
is replaced and SESSION_SECRET is added only if it is missing or empty, so existing
logins stay valid. Other lines are left as they are.
"""

import argparse
import getpass
import re
import secrets
import sys
from pathlib import Path

from app.api.security import hash_password

MIN_LENGTH = 12


def ask_password() -> str | None:
    password = getpass.getpass("Dashboard password: ")
    if len(password) < MIN_LENGTH:
        print(f"Use at least {MIN_LENGTH} characters.")
        return None
    if getpass.getpass("Again: ") != password:
        print("The two passwords differ.")
        return None
    return password


def set_line(text: str, key: str, value: str, only_if_empty: bool = False) -> str:
    """Replace KEY=... in .env text, or append it. Single quotes stop Compose reading $."""
    line = f"{key}='{value}'"
    pattern = re.compile(rf"^{key}=(.*)$", re.MULTILINE)
    match = pattern.search(text)
    if match is None:
        return text.rstrip("\n") + f"\n{line}\n"
    if only_if_empty and match.group(1).strip("'\" "):
        return text
    return pattern.sub(lambda _: line, text, count=1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", type=Path, help="update this .env file")
    args = parser.parse_args()
    password = ask_password()
    if password is None:
        return 1
    hashed, secret = hash_password(password), secrets.token_urlsafe(48)
    if args.write is None:
        print(f"DASHBOARD_PASSWORD_HASH='{hashed}'")
        print(f"SESSION_SECRET='{secret}'")
        return 0
    text = args.write.read_text(encoding="utf-8")
    text = set_line(text, "DASHBOARD_PASSWORD_HASH", hashed)
    text = set_line(text, "SESSION_SECRET", secret, only_if_empty=True)
    args.write.write_text(text, encoding="utf-8")
    print(f"Updated {args.write}. Restart the api to use it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
