"""Make the dashboard password hash and a session secret for .env.

python -m scripts.hash_password

Asks for the password (not shown, not saved). Paste both lines into .env.
Keep the single quotes: they stop Docker Compose from reading the $ signs.
"""

import getpass
import secrets
import sys

from app.api.security import hash_password

MIN_LENGTH = 12


def main() -> int:
    password = getpass.getpass("Dashboard password: ")
    if len(password) < MIN_LENGTH:
        print(f"Use at least {MIN_LENGTH} characters.")
        return 1
    if getpass.getpass("Again: ") != password:
        print("The two passwords differ.")
        return 1
    print(f"DASHBOARD_PASSWORD_HASH='{hash_password(password)}'")
    print(f"SESSION_SECRET='{secrets.token_urlsafe(48)}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
