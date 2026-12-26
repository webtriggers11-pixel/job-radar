"""Clean raw alert emails into test fixtures.

  python -m scripts.clean_emails [--redact "Your Name"] ... [FILE.eml ...]

Reads the given files, or backend/private/raw_emails/*.eml (git-ignored), and
writes tests/fixtures/emails/<site>_<n>.eml, numbered after the existing ones:
  - only From, Subject, Date and a fake Message-ID
  - only the plain-text body; when that is only a stub (hirist) the HTML, with
    images, styles and comments removed and tracked links unwrapped
  - every email address replaced, tracking and sign-in parameters removed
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
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from app.parsers.base import URL_PATTERN, read_email, site_for

BACKEND = Path(__file__).resolve().parents[1]
RAW_DIR = BACKEND / "private" / "raw_emails"
OUT_DIR = BACKEND / "tests" / "fixtures" / "emails"

KEEP_PARAMS = {"jk", "q", "l", "hl", "co", "jobId"}
EMAIL_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Click trackers that wrap the real address: .../CL0/<encoded url>/<n>/<token>
TRACKER = re.compile(r"^https?://postoffice\.hirist\.com/CL0/([^/]+(?:/[^/]+)*?)/\d+/[0-9a-f]{16}-")
PLAIN_STUB_CHARS = 200
HREF = re.compile(r"""href\s*=\s*"([^"]*)\"""", re.IGNORECASE)


def clean_url(url: str) -> str:
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k in KEEP_PARAMS]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def unwrap(url: str) -> str:
    match = TRACKER.match(url)
    return unquote(match.group(1)) if match else url


def clean_html(html: str, redact: list[str]) -> str:
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    html = re.sub(r"<(style|head)\b.*?</\1>", "", html, flags=re.S | re.I)
    html = re.sub(r"<img\b[^>]*>", "", html, flags=re.I)
    html = re.sub(r'\s(?:style|src|srcset)="[^"]*"', "", html, flags=re.I)
    html = HREF.sub(lambda m: f'href="{clean_url(unwrap(m.group(1)))}"', html)
    return clean_text(html, redact)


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
    plain = original.get_body(preferencelist=("plain",))
    plain_text = plain.get_content().strip() if plain is not None else ""
    if alert.html and len(plain_text) < PLAIN_STUB_CHARS:  # "Please Enable HTML"
        cleaned.set_content(clean_html(alert.html, redact), subtype="html", cte="8bit")
    else:
        cleaned.set_content(clean_text(alert.text, redact), cte="8bit")
    return bytes(cleaned)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.clean_emails")
    parser.add_argument("--redact", action="append", default=[], help="text to remove")
    parser.add_argument("files", nargs="*", type=Path, help="emails to clean (default: all)")
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    counters: dict[str, int] = {}
    for path in args.files or sorted(RAW_DIR.glob("*.eml")):
        raw = path.read_bytes()
        site = site_for(read_email(raw)) or "unknown"
        if site not in counters:
            counters[site] = len(list(OUT_DIR.glob(f"{site}_*.eml"))) if args.files else 0
        counters[site] = counters.get(site, 0) + 1
        out = OUT_DIR / f"{site}_{counters[site]}.eml"
        out.write_bytes(clean_message(raw, len(list(OUT_DIR.glob("*.eml"))) + 1, args.redact))
        print(f"{path.name[:50]} -> {out.name}")
    print("Review the files in tests/fixtures/emails before committing them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
