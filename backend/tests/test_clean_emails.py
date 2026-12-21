from email import policy
from email.parser import BytesParser

from scripts.clean_emails import clean_message, clean_text, clean_url

RAW = (
    b"From: Indeed <donotreply@jobalert.indeed.com>\r\n"
    b"To: Asha Rao <asha.rao@gmail.com>\r\n"
    b"Delivered-To: asha.rao@gmail.com\r\n"
    b"Subject: Dev at Acme. 1 python job\r\n"
    b"Date: Sun, 20 Dec 2026 12:24:23 +0000\r\n"
    b"Message-ID: <real-id@indeed.com>\r\n\r\n"
    b"Hello Asha Rao (asha.rao@gmail.com)\r\n"
    b"https://in.indeed.com/rc/clk/dl?jk=abc123&tk=SECRET&qd=SECRET&bb=SECRET\r\n"
)


def test_clean_url_keeps_only_safe_params():
    url = "https://in.indeed.com/rc/clk/dl?jk=abc&tk=x&alid=y&tmtk=z&q=python"
    assert clean_url(url) == "https://in.indeed.com/rc/clk/dl?jk=abc&q=python"


def test_clean_text_redacts():
    assert clean_text("Hi Asha, mail asha@x.com", ["asha"]) == "Hi REDACTED, mail user@example.com"


def test_clean_message_removes_personal_data():
    cleaned = clean_message(RAW, 7, ["Asha Rao"])
    text = cleaned.decode()
    for secret in ("asha", "SECRET", "real-id", "Delivered-To", "To:"):
        assert secret.lower() not in text.lower()
    message = BytesParser(policy=policy.default).parsebytes(cleaned)
    assert message["Message-ID"] == "<fixture-7@example.test>"
    assert message["From"] == "Indeed <donotreply@jobalert.indeed.com>"
    assert "jk=abc123" in message.get_content()
