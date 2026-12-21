"""Duplicate detection. Pure functions: no network or database. See TDD section 7."""

import hashlib
import re

LEGAL_SUFFIXES = {
    "pvt", "private", "ltd", "limited", "inc", "llc", "llp", "corp",
    "corporation", "co", "plc", "gmbh", "pte", "india",
}  # fmt: skip
LOCATION_SPLIT = re.compile(r"[,;/|(]| - ")
LEVEL_RANK = {"partial": 0, "full": 1}


def normalise(text: str | None) -> str:
    """Lowercase, letters and digits only, single spaces."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def normalise_company(company: str | None) -> str:
    words = normalise(company).split()
    while len(words) > 1 and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def city_of(location: str | None) -> str:
    """First place in a location string: 'Pune, Maharashtra, India' -> 'pune'."""
    first = LOCATION_SPLIT.split(location or "", maxsplit=1)[0]
    return normalise(first)


def fingerprint(company: str, title: str, location: str | None) -> str:
    key = f"{normalise_company(company)}|{normalise(title)}|{city_of(location)}"
    return hashlib.sha256(key.encode()).hexdigest()


def merge_description(
    old_text: str | None, old_level: str, new_text: str | None, new_level: str
) -> tuple[str | None, str, bool]:
    """Keep the better description. Returns (text, level, upgraded_to_full)."""
    if not new_text:
        return old_text, old_level, False
    if not old_text:
        return new_text, new_level, LEVEL_RANK[new_level] > LEVEL_RANK[old_level]
    if LEVEL_RANK[new_level] > LEVEL_RANK[old_level]:
        return new_text, new_level, True
    if LEVEL_RANK[new_level] == LEVEL_RANK[old_level] and len(new_text) > len(old_text):
        return new_text, old_level, False
    return old_text, old_level, False
