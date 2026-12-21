import pytest

from app.services.dedupe import (
    city_of,
    fingerprint,
    merge_description,
    normalise,
    normalise_company,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Python   Backend-Developer ", "python backend developer"),
        ("Sr. Engineer (L2)", "sr engineer l2"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalise(raw, expected):
    assert normalise(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Acme Labs Pvt. Ltd.", "acme labs"),
        ("Acme Labs Private Limited", "acme labs"),
        ("ACME LABS", "acme labs"),
        ("Acme Labs India Pvt Ltd", "acme labs"),
        ("Limited", "limited"),  # never strip to nothing
        (None, ""),
    ],
)
def test_normalise_company(raw, expected):
    assert normalise_company(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Pune, Maharashtra, India", "pune"),
        ("Navi Mumbai", "navi mumbai"),
        ("Mumbai / Remote", "mumbai"),
        ("Bengaluru (Remote)", "bengaluru"),
        ("Remote", "remote"),
        (None, ""),
        ("", ""),
    ],
)
def test_city_of(raw, expected):
    assert city_of(raw) == expected


def test_fingerprint_matches_same_job_written_differently():
    a = fingerprint("Acme Labs Pvt Ltd", "Python Backend Engineer", "Pune, Maharashtra")
    b = fingerprint("ACME LABS", "python  backend engineer", "Pune, Maharashtra, India")
    assert a == b


@pytest.mark.parametrize(
    ("other_company", "other_title", "other_location"),
    [
        ("Other Co", "Python Backend Engineer", "Pune"),
        ("Acme Labs", "Senior Python Backend Engineer", "Pune"),
        ("Acme Labs", "Python Backend Engineer", "Mumbai"),
        ("Acme Labs", "Python Backend Engineer", None),
    ],
)
def test_fingerprint_differs(other_company, other_title, other_location):
    base = fingerprint("Acme Labs", "Python Backend Engineer", "Pune")
    assert fingerprint(other_company, other_title, other_location) != base


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ((None, "partial"), (None, "partial"), (None, "partial", False)),
        ((None, "partial"), ("snippet", "partial"), ("snippet", "partial", False)),
        ((None, "partial"), ("full text", "full"), ("full text", "full", True)),
        (("snippet", "partial"), ("full text", "full"), ("full text", "full", True)),
        (("short", "partial"), ("much longer", "partial"), ("much longer", "partial", False)),
        (("much longer", "partial"), ("short", "partial"), ("much longer", "partial", False)),
        (("full text", "full"), ("a much longer snippet", "partial"), ("full text", "full", False)),
        (("full text", "full"), (None, "full"), ("full text", "full", False)),
        (("full", "full"), ("full but longer", "full"), ("full but longer", "full", False)),
    ],
)
def test_merge_description(old, new, expected):
    assert merge_description(*old, *new) == expected
