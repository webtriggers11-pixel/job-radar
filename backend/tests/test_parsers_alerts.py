"""LinkedIn and hirist alert emails: every sample gives the correct title, company and link."""

from datetime import datetime
from pathlib import Path

import pytest

from app.parsers import hirist, linkedin
from app.parsers.base import ALERT_SENDERS, get_parser, imap_from, read_email, site_for
from app.services.rules import parse_experience

EMAILS = Path(__file__).parent / "fixtures" / "emails"
LI = "https://www.linkedin.com/jobs/view/"
HI = "https://www.hirist.com/j/"


def load(name: str):
    return read_email((EMAILS / name).read_bytes())


# (title, company, location, job id) for every job in every sample, checked by hand.
LINKEDIN = {
    "linkedin_1.eml": [
        ("Sr. Engineer - Cloud", "CrowdStrike", "Pune/Pimpri-Chinchwad Area", "4470863472"),
        ("AWS Cloud Engineer – Development, Automation & AI", "Barclays", "Pune Division", "4503515867"),
        ("Senior Software Engineer - Data License Analytics, Pune", "Bloomberg", "Pune Division", "4504200834"),
        ("Senior Backend Engineer", "Check Point Software", "Pune/Pimpri-Chinchwad Area", "4498170399"),
        ("Staff Software Development Engineer (Product Security)", "Lattice Semiconductor", "Pune Division", "4506158628"),
        ("AI/ML Engineer", "Dassault Systèmes", "Pune/Pimpri-Chinchwad Area", "4506174268"),
    ],
    "linkedin_2.eml": [
        ("Assistant Manager - Data Engineer", "BNP Paribas", "Mumbai", "4489932102"),
        ("Lead Software Engineer - Full Stack/AI Engineer", "JPMorganChase", "Mumbai", "4506168119"),
        ("Markets- Commodities Systematic Trading-Vice President/Associate-Mumbai", "JPMorganChase", "Mumbai", "4464398099"),
        ("Senior Software Engineer", "Blenheim Chalcot India", "Mumbai Metropolitan Region", "4437412797"),
    ],
    "linkedin_3.eml": [
        ("Software Engineer I (Backend)", "PUMA Group", "Pune Division", "4490364317"),
        ("Custom AI - Software Engineer II - Sales & Service - Customer", "Deloitte", "Pune Division", "4497134802"),
        ("Python AI/ML Engineer", "Persistent Systems", "Pune Division", "4506330508"),
        ("Senior Python Developer - Commodities Index - Assistant Vice President", "Citi", "Pune Division", "4505229214"),
        ("Software Engineer II (Backend) - Consumer Intelligence & Engagement", "PUMA Group", "Pune Division", "4506363210"),
        ("Senior Python Developer", "Persistent Systems", "Pune Division", "4506319976"),
    ],
}  # fmt: skip

# (title, company, location, link path after /j/) for every job in every sample.
HIRIST = {
    "hirist_1.eml": [
        ("Senior Backend Engineer", "Tanuja Bagauli", "Shillong/Meghalaya", "senior-backend-engineer-1687768"),
    ],
    "hirist_2.eml": [
        ("Senior Backend Developer", "Sumanel Technology Ventures", "Pune", "chat360-senior-backend-developer-pythondjango-1691500"),
        ("Software Development Engineer II - Backend Development", "HiringBlaze", "Hyderabad/Bangalore", "software-development-engineer-ii-python-3-6-yrs-1690755"),
        ("Backend Engineer", "Giskard Datatech", "Bangalore", "trendlyne-backend-engineer-python-1687904"),
        ("Backend Engineer", "HiringBlaze", "Bangalore", "backend-engineer-javapythonc-3-6-yrs-1690717"),
        ("Software Development Engineer II", "Firstprinciple Appsforbharat", "Bangalore", "appsforbharat-software-development-engineer-ii-backend-development-1688780"),
        ("Backend Engineer", "HyrEzy Talent Solutions", "Bangalore", "backend-engineersde-ii-1688053"),
        ("Senior Backend Developer", "Netcore Cloud", "Mumbai", "netcore-cloud-senior-backend-developer-gopython-1686762"),
        ("Software Engineer", "Arista Networks", "Bangalore", "arista-networks-software-engineer-backend-1690410"),
    ],
    "hirist_3.eml": [
        ("AI Research Scientist - Speech AI", "Physicswallah", "Bangalore/Noida", "physicswallah-ai-research-scientist-speech-ai-1690999"),
        ("Business Analyst - Calypso", "Unknown company", "Hyderabad/Bangalore/Delhi NCR", "business-analyst-calypso-1691408"),
        ("Data Analyst - Data Quality", "Draup", "Bangalore", "draup-data-analyst-data-quality-1691445"),
        ("Senior Innovation Engineer", "Unknown company", "Bangalore", "senior-innovation-engineer-1691460"),
        ("Senior Professional Services Engineer", "NICE", "Pune", "nice-senior-professional-services-engineer-1691523"),
        ("ETL Tester", "Neoware Technology Solutions", "Chennai/Bangalore", "neoware-technology-solutions-etl-tester-1691520"),
        ("Machine Learning Engineer", "JForce Solutions", "Mumbai", "jforce-solutions-machine-learning-engineer-1691376"),
        ("Senior Technical Support Consultant - Cortex", "Palo Alto Networks", "Bangalore", "palo-alto-networks-senior-technical-support-consultant-cortex-1691254"),
        ("Operations Research/Optimization Specialist", "Netlink", "Bangalore", "netlink-operations-researchoptimization-specialist-1690841"),
        ("Senior Backend Developer - Node.js/Express.js", "Unknown company", "Mumbai", "senior-backend-developer-node-jsexpress-js-1691552"),
        ("Java Developer - Microservices Architecture", "Unknown company", "Bangalore/Gurgaon/Gurugram", "java-developer-microservices-architecture-2-5-yrs-1691535"),
        ("Senior Software Development Engineer - React", "Unknown company", "Bangalore", "senior-software-development-engineer-react-3-6-yrs-1691469"),
    ],
    "hirist_4.eml": [
        ("Frontend Engineer", "Bluecrux", "Bangalore", "frontend-engineer-1690917"),
    ],
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(LINKEDIN))
def test_linkedin_title_company_location_link(name):
    email = load(name)
    assert site_for(email) == "linkedin"
    jobs = get_parser("linkedin")(email)
    got = [(j.title, j.company, j.location, j.url, j.external_id) for j in jobs]
    assert got == [(t, c, loc, f"{LI}{i}/", i) for t, c, loc, i in LINKEDIN[name]]
    assert all(j.source == "linkedin" and j.description_level == "partial" for j in jobs)


@pytest.mark.parametrize("name", sorted(LINKEDIN))
def test_linkedin_first_job_matches_subject(name):
    """LinkedIn names the first job in the subject: an independent check."""
    email = load(name)
    title, company, _, _ = LINKEDIN[name][0]
    assert title in email.subject and company in email.subject


@pytest.mark.parametrize("name", sorted(HIRIST))
def test_hirist_title_company_location_link(name):
    email = load(name)
    assert site_for(email) == "hirist"
    jobs = get_parser("hirist")(email)
    got = [(j.title, j.company, j.location, j.url) for j in jobs]
    assert got == [(t, c, loc, HI + path) for t, c, loc, path in HIRIST[name]]
    assert all(j.external_id == j.url.rsplit("-", 1)[1] for j in jobs)
    assert all(j.source == "hirist" for j in jobs)


def test_hirist_years_reach_the_experience_rule():
    digest = hirist.parse(load("hirist_2.eml"))
    assert parse_experience(digest[0].title, digest[0].description) == (3, 5)
    weekly = hirist.parse(load("hirist_3.eml"))
    assert parse_experience(weekly[6].title, weekly[6].description) == (0, 2)
    single = hirist.parse(load("hirist_1.eml"))[0]
    assert parse_experience(single.title, single.description) == (4, 9)


def test_hirist_single_job_has_the_full_description():
    job = hirist.parse(load("hirist_4.eml"))[0]
    assert job.description_level == "full"
    assert job.description.startswith("Skills: React.js, Javascript, HTML\nExperience: 2-4 years")
    assert "Must be proficient with ReactJS." in job.description
    assert "Early applicants" not in job.description
    assert "Applies are a click away" not in job.description


def test_hirist_lists_are_rough():
    for name in ("hirist_2.eml", "hirist_3.eml"):
        assert {j.description_level for j in hirist.parse(load(name))} == {"partial"}


def test_hirist_weekly_list_dates():
    email = load("hirist_3.eml")
    jobs = hirist.parse(email)
    assert jobs[0].posted_at.date().isoformat() == "2026-12-22"
    assert jobs[1].posted_at.date().isoformat() == "2026-12-24"


def test_hirist_december_job_in_a_january_email():
    received = datetime(2027, 1, 2, 9, 0)
    assert hirist._posted_at("30", "12", received).year == 2026


def test_hirist_links_drop_tracking_and_sign_in():
    tracked = (
        "https://postoffice.hirist.com/CL0/https:%2F%2Fwww.hirist.com%2Fone-click-apply"
        "%3FjobId=1687768%26jsAuth=secret/1/0101-abc/xyz=452"
    )
    assert hirist.job_link(tracked, "Senior Backend Engineer") == (
        "1687768",
        HI + "senior-backend-engineer-1687768",
    )
    path = "https://postoffice.hirist.com/CL0/https:%2F%2Fwww.hirist.com%2Fj%2Fx-y-1690999%3Fref=ep/1/a"
    assert hirist.job_link(path) == ("1690999", HI + "x-y-1690999")
    assert hirist.job_link("https://www.hirist.com/course/IIT-Patna") is None


def test_hirist_unknown_layout_gives_nothing():
    raw = (
        b"From: hirist.com <info@hirist.com>\r\nSubject: x\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n\r\n<p>New layout</p>\r\n"
    )
    assert hirist.parse(read_email(raw)) == []


def test_linkedin_unknown_layout_gives_nothing():
    raw = b"From: LinkedIn <jobalerts-noreply@linkedin.com>\r\nSubject: x\r\n\r\nNew layout\r\n"
    assert linkedin.parse(read_email(raw)) == []


def test_other_linkedin_mail_is_not_an_alert():
    raw = b"From: LinkedIn <messages-noreply@linkedin.com>\r\nSubject: x\r\n\r\nhello\r\n"
    assert site_for(read_email(raw)) is None


def test_imap_search_values():
    assert imap_from(ALERT_SENDERS["indeed"]) == "@jobalert.indeed.com"
    assert imap_from(ALERT_SENDERS["linkedin"]) == "jobalerts-noreply@linkedin.com"
    assert imap_from(ALERT_SENDERS["hirist"]) == "@hirist.com"
