from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.profile import Candidate, Filters
from app.services import rules

NOW = datetime(2026, 12, 23, tzinfo=UTC)
FILTERS = Filters(blocked_companies=["Envecon Software"])  # default title lists
CANDIDATE = Candidate(min_ctc_lpa=6)


@dataclass
class FakeJob:
    title: str = "Python Backend Developer"
    company: str = "Acme Labs"
    location: str | None = "Pune, Maharashtra"
    description: str | None = None
    posted_at: datetime | None = None
    min_exp: int | None = None
    salary_text: str | None = None
    description_level: str | None = "partial"


def check(**kw):
    return rules.check(FakeJob(**kw), FILTERS, CANDIDATE, NOW)


@pytest.mark.parametrize(
    ("location", "title", "reason"),
    [
        ("Pune, Maharashtra", "Dev", None),
        ("Andheri East, Mumbai", "Dev", None),
        ("Vashi", "Dev", None),
        ("Hinjewadi", "Dev", None),
        ("Thane West", "Dev", None),
        ("Bangalore / Mumbai", "Dev", None),
        (None, "Dev", None),
        ("", "Dev", None),
        ("India", "Dev", None),
        ("Multiple locations", "Dev", None),
        ("Remote", "Dev", None),
        ("Home based - Worldwide", "Dev", None),
        ("Home based - APAC", "Dev", None),
        ("Bangalore (Remote)", "Dev", None),
        ("Remote, India", "Dev", None),
        ("Delhi", "Dev (Remote)", None),
        ("Bengaluru, Karnataka", "Dev", "location: Bengaluru, Karnataka"),
        ("Hyderabad", "Dev", "location: Hyderabad"),
        ("Home based - EMEA", "Dev", "remote outside India: Home based - EMEA"),
        ("Remote - Poland", "Dev", "remote outside India: Remote - Poland"),
        ("London, UK", "Dev", "location: London, UK"),
    ],
)
def test_location(location, title, reason):
    assert rules.location_reason(location, title, FILTERS) == reason


def test_remote_can_be_turned_off():
    filters = Filters(allow_remote_india=False)
    assert rules.location_reason("Remote", "Dev", filters) == "remote not wanted"
    assert rules.location_reason("Pune (Remote)", "Dev", filters) is None


@pytest.mark.parametrize(
    ("location", "points"),
    [("Pune", 10), ("Remote", 10), ("Home based - Worldwide", 10), ("India", 0), ("IN", 0),
     ("Remote, India", 10), ("Maharashtra", 5),
     (None, 5), ("Bengaluru", 0)],
)  # fmt: skip
def test_location_points(location, points):
    assert rules.location_points(location, "Dev", FILTERS) == points


@pytest.mark.parametrize(
    ("title", "description", "expected"),
    [
        ("Backend Dev", "We need 3-5 years of experience in Python.", (3, 5)),
        ("Backend Dev", "Experience: 2 to 4 years", (2, 4)),
        ("Backend Dev", "5+ years of experience; 2+ years with Django", (5, None)),
        ("Backend Dev", "At least 3 years experience building APIs", (3, None)),
        ("Backend Dev", "Minimum of 4 years of relevant experience", (4, None)),
        ("Backend Dev", "Experience 4 years in backend development", (4, None)),
        ("Backend Dev", "3 years of Python backend experience", (3, None)),
        ("Backend Dev (3-5 yrs)", None, (3, 5)),
        ("Senior Engineer 5+ Yrs", "", (5, None)),
        ("Backend Dev", "Founded 25 years ago, we serve 10 countries.", (None, None)),
        ("Backend Dev", "Our 30+ years history in finance", (None, None)),
        ("Backend Dev", "", (None, None)),
        ("Backend Dev", None, (None, None)),
        ("Backend Dev", "Fresher or 0-1 years experience", (0, 1)),
    ],
)
def test_parse_experience(title, description, expected):
    assert rules.parse_experience(title, description) == expected


@pytest.mark.parametrize(
    ("text", "lpa"),
    [
        ("₹6,00,000 - ₹8,00,000 a year", 8.0),
        ("₹25,000 - ₹35,000 a month", 4.2),
        ("6-8 LPA", 8.0),
        ("Up to 12 lakhs per annum", 12.0),
        ("INR 1200000-1800000 per year", 18.0),
        ("50k per month", 6.0),
        ("1.2 Cr", 120.0),
        ("500000-700000 INR (estimated)", None),
        ("$120,000 - $150,000", None),
        ("USD 100000-150000 year", None),
        ("₹500 an hour", None),
        ("Competitive", None),
        (None, None),
        ("", None),
    ],
)
def test_max_salary_lpa(text, lpa):
    assert rules.max_salary_lpa(text) == lpa


@pytest.mark.parametrize(
    ("title", "reason"),
    [
        ("Python Backend Developer", None),
        ("SDE 2", None),
        ("AI Engineer", None),
        ("Member of Technical Staff", None),
        ("Full Stack Developer", None),
        ("Back-End Engineer", None),
        ("Senior Product Engineer", None),
        ("GenAI Platform Engineer", None),
        ("JavaScript Developer", None),  # whole words: javascript is not java
        ("Internal Tools Developer", None),  # whole words: internal is not intern
        ("PYTHON DEVELOPER", None),
        ("Java Backend Developer", "title_keyword: has java"),
        ("Python / Java Developer", "title_keyword: has java"),  # exclude wins
        (".NET Developer", "title_keyword: has .net"),
        ("Front-End Developer", "title_keyword: has front-end"),
        ("React Native Developer", "title_keyword: has react native"),
        ("QA Engineer", "title_keyword: has qa"),
        ("Software Test Engineer", "title_keyword: has test"),
        ("DevOps Engineer", "title_keyword: has devops"),
        ("Engineering Manager, Platform", "title_keyword: no target word"),  # senior rule first
        ("Software Engineering Intern", "title_keyword: has intern"),
        ("SAP ABAP Developer", "title_keyword: has sap"),
        ("Data Analyst", "title_keyword: has data analyst"),
        ("Graphic Designer", "title_keyword: no target word"),
        ("Data Engineer", "title_keyword: no target word"),
    ],
)
def test_title(title, reason):
    assert rules.title_reason(title, FILTERS) == reason


def test_empty_lists_turn_the_title_rule_off():
    filters = Filters(title_keywords=[], excluded_title_words=[])
    assert rules.title_reason("Graphic Designer", filters) is None
    assert rules.title_reason("Java Developer", filters) is None


@pytest.mark.parametrize(
    ("company", "blocked"),
    [
        ("Envecon Software", True),
        ("Envecon Software Pvt Ltd", True),
        ("ENVECON SOFTWARE PRIVATE LIMITED", True),
        ("Envecon", True),
        ("Envecon Software Solutions", True),
        ("Acme Labs", False),
        ("Software Envecon", False),
    ],
)
def test_blocked_company(company, blocked):
    assert rules.company_blocked(company, ["Envecon Software"]) is blocked


def test_check_passes_a_good_job():
    assert check() is None


def test_missing_information_passes():
    job = FakeJob(location=None, description=None, posted_at=None, salary_text=None)
    assert rules.check(job, FILTERS, CANDIDATE, NOW) is None


def test_check_reasons_in_order():
    assert check(posted_at=NOW - timedelta(days=15)) == "older than 14 days"
    assert check(posted_at=NOW - timedelta(days=13)) is None
    assert check(min_exp=5) == "needs 5+ years"
    assert check(min_exp=4) is None
    assert check(company="Envecon Software Pvt Ltd") == "blocked company"
    assert check(title="Engineering Manager") == "senior title: manager"
    assert check(location="Chennai") == "location: Chennai"
    assert check(salary_text="₹30,000 a month") == "salary below minimum"
    assert check(salary_text="₹6,00,000 a year") is None
    assert check(salary_text="300000-400000 INR (estimated)") is None


def test_no_minimum_ctc_means_no_salary_rule():
    job = FakeJob(salary_text="₹10,000 a month")
    assert rules.check(job, FILTERS, Candidate(), NOW) is None


def test_india_only_is_not_remote_unless_it_says_so():
    assert rules.location_reason("India", "Dev", FILTERS) is None  # passes
    assert rules.location_points("India", "Dev", FILTERS) == 0
    assert rules.location_points("India", "Remote Python Developer", FILTERS) == 10


def test_bangalore_names_match_either_spelling():
    for cities in (["Bengaluru"], ["Bangalore"]):
        assert rules.in_allowed_city("Bangalore Urban", cities)
        assert rules.in_allowed_city("Bengaluru, KA", cities)


def test_new_cities_get_full_points():
    filters = Filters(locations=["Pune", "Bengaluru", "Bangalore", "Nashik"])
    for place in ("Bengaluru, Karnataka", "Whitefield", "Bangalore", "Nasik", "Nashik, MH"):
        assert rules.location_points(place, "Dev", filters) == 10, place
        assert rules.location_reason(place, "Dev", filters) is None, place


def test_research_titles_are_excluded():
    from app.profile import Filters

    words = Filters().excluded_title_words
    assert {"scientist", "research", "researcher"} <= set(words)


def test_forward_deployed_titles_pass_the_title_filter():
    from app.profile import Filters

    filters = Filters()
    assert rules.title_reason("Forward Deployed Engineer", filters) is None
    assert rules.title_reason("Senior Forward Deployed Engineer", filters) is None
    assert (
        rules.title_reason("Forward Deployed Engineer, Sales", filters) is not None
    )  # still excluded
