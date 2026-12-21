"""Clean raw alert emails into test fixtures.

  python -m scripts.clean_emails [--redact "Your Name"] ...

Reads backend/private/raw_emails/*.eml (git-ignored) and writes
tests/fixtures/emails/<site>_<n>.eml with:
  - only From, Subject, Date and a fake Message-ID
  - only the plain-text body
  - every email address replaced, tracking query parameters removed
  - any --redact text replaced
Review the output before committing it.
"""

import argparse
import re
import sys
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.parsers.base import URL_PATTERN, read_email, site_for

BACKEND = Path(__file__).resolve().parents[1]
RAW_DIR = BACKEND / "private" / "raw_emails"
OUT_DIR = BACKEND / "tests" / "fixtures" / "emails"

KEEP_PARAMS = {"jk", "q", "l", "hl", "co"}
EMAIL_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def clean_url(url: str) -> str:
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k in KEEP_PARAMS]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def clean_text(text: str, redact: list[str]) -> str:
    text = URL_PATTERN.sub(lambda m: clean_url(m.group(0)), text)
    text = EMAIL_ADDRESS.sub("user@example.com", text)
    for value in redact:
        text = re.sub(re.escape(value), "REDACTED", text, flags=re.IGNORECASE)
    return text


def clean_message(raw: bytes, number: int, redact: list[str]) -> bytes:
    original = BytesParser(policy=policy.default).parsebytes(raw)
    alert = read_email(raw)
    cleaned = EmailMessage()
    cleaned["From"] = str(original["From"])
    cleaned["Subject"] = clean_text(alert.subject, redact)
    cleaned["Date"] = str(original["Date"])
    cleaned["Message-ID"] = f"<fixture-{number}@example.test>"
    cleaned.set_content(clean_text(alert.text, redact), cte="8bit")
    return bytes(cleaned)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.clean_emails")
    parser.add_argument("--redact", action="append", default=[], help="text to remove")
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    counters: dict[str, int] = {}
    for path in sorted(RAW_DIR.glob("*.eml")):
        raw = path.read_bytes()
        site = site_for(read_email(raw)) or "unknown"
        counters[site] = counters.get(site, 0) + 1
        out = OUT_DIR / f"{site}_{counters[site]}.eml"
        out.write_bytes(clean_message(raw, len(list(OUT_DIR.glob("*.eml"))) + 1, args.redact))
        print(f"{path.name[:50]} -> {out.name}")
    print("Review the files in tests/fixtures/emails before committing them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
