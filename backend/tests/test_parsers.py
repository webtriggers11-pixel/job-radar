"""Done when: all sample emails give the correct title, company and link."""

from pathlib import Path

import pytest

from app.parsers import indeed
from app.parsers.base import read_email, site_for

EMAILS = Path(__file__).parent / "fixtures" / "emails"
VIEW = "https://in.indeed.com/viewjob?jk="

# (title, company, job key) for every job in every sample, checked by hand.
EXPECTED = {
    "indeed_1.eml": [
        ("Jr. QA Engineer (Testing)", "Icogz Pvt Ltd", "7d1a14efe8f3892f"),
    ],
    "indeed_2.eml": [
        ("Junior AI Engineer", "NextWave Consulting", "0920086338384aca"),
        ("Python/Django Developer", "Sky Onn Technologies Private Limited", "477edf2af56b30ed"),
        ("Cloud Developer", "Tvh India Private Ltd", "7973cc7a9143dd5d"),
        ("Angular Developer (Angular + Python)", "Diginnovators Solutions Private Limited", "e8f8fd00c7e43625"),
        ("Tech Lead - Full Stack Developer", "Diginnovators Solutions Private Limited", "382c2f19693d4cec"),
        ("SAP BTP Cloud Developer - VOIS", "Vodafone", "88d149e0b0059882"),
        ("Support Engineer", "The Magnum Ice Cream Company", "f8bd1f17282a5e07"),
        ("Java Backend Developer", "Persistent", "5b44f6da46b3783f"),
        ("Python Lead", "Persistent", "79f187be8f6952c1"),
        ("Senior Backend Engineer", "NG Global (IT) Services India Private Limited", "37dfc12301da71fc"),
        ("API Gateway Architect", "Sopra Steria", "60edc0493407c686"),
        ("Senior Engineering Lead", "Persistent", "974e8966ff90bd63"),
        ("VP - Automation & Process Management", "Vodafone Idea", "35c37ba405f96aa5"),
        ("Senior Dev QA-Games", "BestQ", "18280715cb44be3f"),
        ("QA Automation Engineer - Java, Spring Boot & AWS (Mid-Level)", "BMW TechWorks India", "7ca135c3304bae73"),
    ],
    "indeed_3.eml": [
        ("Software Engineer (Fullstack)", "Tandems", "1d9357935e7f481a"),
        ("Python Full Stack Developer", "Technology Next", "792fe7e49aea9b07"),
        ("Senior Front-End Developer (Python, Streamlit)", "EPAM Systems, Inc.", "52fc25727de274f3"),
    ],
    "indeed_4.eml": [
        ("Software Engineer (Fullstack)", "Tandems", "1d9357935e7f481a"),
        ("Full Stack AI Developer", "InfoGrowth", "bab991b63547072a"),
        ("front-end-developer", "InfoGrowth", "b2244688e51e0fc6"),
        ("Python Full Stack Developer II Trading Knowledge must", "Quantified Ante", "5485dc621caff9fd"),
        ("Senior Front-End Developer (Python, Streamlit)", "EPAM Systems, Inc.", "52fc25727de274f3"),
        ("Full Stack Developer Lead (Java + Salesforce)", "Kasmoprav", "e8ad3d81eb0dccad"),
    ],
}  # fmt: skip


def load(name: str):
    return read_email((EMAILS / name).read_bytes())


def test_every_fixture_has_expectations():
    from tests.test_parsers_alerts import HIRIST, LINKEDIN

    expected = [*EXPECTED, *LINKEDIN, *HIRIST]
    assert sorted(p.name for p in EMAILS.glob("*.eml")) == sorted(expected)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_indeed_title_company_link(name):
    email = load(name)
    assert site_for(email) == "indeed"
    jobs = indeed.parse(email)
    got = [(j.title, j.company, j.url) for j in jobs]
    assert got == [(t, c, VIEW + jk) for t, c, jk in EXPECTED[name]]
    assert all(j.external_id == jk for j, (_, _, jk) in zip(jobs, EXPECTED[name], strict=True))


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_first_job_matches_subject(name):
    """Indeed puts the first job in the subject: an independent check."""
    email = load(name)
    title, company, _ = EXPECTED[name][0]
    assert email.subject.startswith(f"{title} at {company}")


def test_indeed_other_fields():
    jobs = indeed.parse(load("indeed_3.eml"))
    first, second = jobs[0], jobs[1]
    assert first.location == "Remote"
    assert first.salary_text is None
    assert first.description.startswith("Comfort with using AI-powered")
    assert first.description_level == "partial"
    assert first.apply_type == "job_board"
    assert first.posted_at.date().isoformat() == "2026-12-19"  # "2 days ago" from 21 Dec
    assert second.salary_text == "₹80,000 - ₹1,00,000 a month"
    assert second.posted_at == load("indeed_3.eml").received_at  # "Just posted"
    assert "**" in second.description  # markdown escapes removed


def test_indeed_location_with_area():
    job = indeed.parse(load("indeed_1.eml"))[0]
    assert job.location == "Oshiwara, Mumbai, Maharashtra"
    assert job.salary_text == "₹8,200 - ₹42,000 a month"


def test_badges_are_not_used_as_description():
    jobs = indeed.parse(load("indeed_2.eml"))
    assert all(
        j.description and j.description not in ("Easily apply", "Responsive employer") for j in jobs
    )


def test_unknown_sender_has_no_parser():
    raw = b"From: someone@example.com\r\nSubject: hi\r\n\r\nhello\r\n"
    assert site_for(read_email(raw)) is None


def test_html_only_email_is_read():
    raw = (
        b"From: Indeed <donotreply@jobalert.indeed.com>\r\nSubject: x\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n\r\n"
        b'<p>Hello</p><a href="https://in.indeed.com/rc/clk?jk=abc">Job</a>\r\n'
    )
    email = read_email(raw)
    assert email.text == "Hello\nJob"
    assert "https://in.indeed.com/rc/clk?jk=abc" in email.links


def test_indeed_returns_nothing_for_unknown_layout():
    raw = b"From: Indeed <donotreply@jobalert.indeed.com>\r\nSubject: x\r\n\r\nNew layout\r\n"
    assert indeed.parse(read_email(raw)) == []
