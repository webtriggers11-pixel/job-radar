"""STRATEGY.md sections 3 and 10: language, product, seniority and scam rules."""

import pytest

from app.services import rules
from tests.test_rules import check

JAVA_JD = (
    "We are hiring a backend engineer. You will build microservices in Java and "
    "Spring Boot, with Hibernate and Kafka. Python scripting is a plus."
)
PYTHON_JD = "Build REST APIs in Python with Django and FastAPI. Some Java knowledge helps."


@pytest.mark.parametrize(
    ("title", "description", "level", "reason"),
    [
        ("Backend Engineer", JAVA_JD, "full", "wrong primary language: Java"),
        ("Backend Engineer", PYTHON_JD, "full", None),
        ("Backend Engineer", "Spring Boot and Java microservices.", "full",
         "wrong primary language: Java"),  # no Python at all
        ("Backend Engineer", "Java and Spring Boot.", "partial", None),  # summary: unknown
        ("Backend Engineer", "C# and ASP.NET Core Web API, .NET 8.", "full",
         "wrong primary language: .NET"),
        ("Backend Engineer", "Laravel and PHP 8 on MySQL.", "full", "wrong primary language: PHP"),
        ("Backend Engineer", "Node.js, Express.js and NestJS. Node experience.", "full",
         "wrong primary language: Node.js"),
        ("Golang Developer", None, "partial", "wrong primary language: Go"),
        ("Node.js Backend Developer", None, "partial", "wrong primary language: Node.js"),
        ("Python Developer (Node.js a plus)", None, "partial", None),
        ("Backend Engineer", "Our stack: JavaScript, TypeScript, Python.", "full", None),
        ("Backend Engineer", "Python Django developer. Kubernetes nodes.", "full", None),
        ("Backend Engineer", None, "full", None),
    ],
)  # fmt: skip
def test_primary_language(title, description, level, reason):
    assert rules.primary_language_reason(title, description, level) == reason


@pytest.mark.parametrize(
    ("title", "description", "reason"),
    [
        ("Maximo Developer", None, "product specialist: Maximo"),
        ("IFS Technical Consultant", None, "product specialist: IFS"),
        ("ServiceNow Developer", None, "product specialist: ServiceNow"),
        ("HxGN EAM Consultant", None, "product specialist: HxGN/Infor EAM"),
        ("Software Engineer", "Maximo automation scripts, Maximo BIRT reports, Maximo MIF.",
         "product specialist: Maximo"),
        ("Software Engineer", "Python APIs that sync with Maximo, Maximo and Maximo.", None),
        ("Software Engineer", "Integrate with SAP once.", None),
        ("Python Developer", None, None),
    ],
)  # fmt: skip
def test_product_specialist(title, description, reason):
    assert rules.product_specialist_reason(title, description) == reason


@pytest.mark.parametrize(
    ("title", "min_exp", "reason"),
    [
        ("Senior Python Developer", None, "senior title: senior"),
        ("Senior Python Developer", 5, "senior title: senior"),
        ("Senior Python Developer", 3, None),
        ("Sr. Backend Engineer", 2, None),
        ("Tech Lead - Python", 6, "senior title: lead"),
        ("Staff Engineer", None, "senior title: staff"),
        ("Principal Engineer", 4, "senior title: principal"),
        ("Solutions Architect", None, "senior title: architect"),
        ("Member of Technical Staff", None, None),
        ("Python Backend Developer", None, None),
    ],
)
def test_senior_title(title, min_exp, reason):
    assert rules.senior_title_reason(title, min_exp) == reason


@pytest.mark.parametrize(
    ("company", "description", "salary", "reason"),
    [
        ("Acme Labs", "Python APIs.", None, None),
        ("", "Python APIs.", None, "scam: no company named"),
        ("Confidential", "Python APIs.", None, "scam: no company named"),
        ("Unknown company", "Python APIs.", None, None),  # Hirist leaves it out
        ("Acme Labs", "A registration fee of Rs 2000 is required.", None,
         "scam: asks for a fee or deposit"),
        ("Acme Labs", "Pay a refundable deposit before joining.", None,
         "scam: asks for a fee or deposit"),
        ("Acme Labs", "We never charge any registration fee.", None, None),
        ("Acme Labs", "Send your CV to jobs.acme@gmail.com", None,
         "scam: personal email or chat number only"),
        ("Acme Labs", "WhatsApp your resume on +91 98765 43210", None,
         "scam: personal email or chat number only"),
        ("Acme Labs", "Send CV to hr.acme@gmail.com or apply at https://acme.example", None, None),
        ("Acme Labs", "Simple typing job, earn per task.", None, "scam: typing job, earn per task"),
        ("Acme Labs", "Python APIs.", "₹40,00,000 - ₹45,00,000 a year", None),  # pay alone: note
        ("Acme Labs", "Pay a registration fee.", "₹40,00,000 - ₹45,00,000 a year",
         "scam: asks for a fee or deposit, pay above 30 LPA"),
        ("Acme Labs", "Python APIs.", "₹8,00,000 a year", None),
    ],
)  # fmt: skip
def test_scam(company, description, salary, reason):
    assert rules.scam_reason(company, description, salary) == reason


def test_check_uses_the_new_rules():
    assert check(company="Confidential") == "scam: no company named"
    assert check(title="Maximo Developer") == "product specialist: Maximo"
    assert (
        check(title="Backend Engineer", description=JAVA_JD, description_level="full")
        == "wrong primary language: Java"
    )
    assert check(title="Senior Python Developer") == "senior title: senior"
    assert check(title="Senior Python Developer", min_exp=2) is None


@pytest.mark.parametrize(
    ("salary", "note"),
    [
        ("2000000-3500000 INR", None),  # Binocs: the lowest figure is 20 LPA
        ("₹40,00,000 - ₹45,00,000 a year", rules.HIGH_PAY_NOTE),
        ("₹3,00,000 a month", rules.HIGH_PAY_NOTE),  # 36 LPA
        ("₹8,00,000 a year", None),
        (None, None),
    ],
)
def test_high_pay_alone_is_a_note(salary, note):
    assert rules.scam_reason("Acme Labs", "Python APIs.", salary) is None
    assert rules.high_pay_note("Acme Labs", "Python APIs.", salary) == note


def test_salary_range():
    assert rules.salary_range_lpa("2000000-3500000 INR") == (20.0, 35.0)
    assert rules.salary_range_lpa("₹50,000 - ₹70,000 a month") == (6.0, 8.4)
    assert rules.salary_range_lpa("$100k") is None
