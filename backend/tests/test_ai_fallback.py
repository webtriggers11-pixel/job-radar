from app.parsers.ai_fallback import extract_with_ai, prepare_text
from app.parsers.base import read_email

RAW = (
    b"From: Alerts <alerts@jobs.example>\r\nSubject: New jobs\r\n\r\n"
    b"Hi user@gmail.com\r\nBackend Dev at Acme, Pune\r\n"
    b"https://jobs.example/view?id=1&token=PERSONAL\r\n"
    b"Data role at Beta\r\nhttps://jobs.example/view?id=2&token=PERSONAL\r\n"
)


def test_prepare_text_hides_links_and_addresses():
    text, links = prepare_text(read_email(RAW).text)
    assert "PERSONAL" not in text and "http" not in text
    assert "gmail" not in text
    assert "[L1]" in text and "[L2]" in text
    assert links[0] == "https://jobs.example/view?id=1&token=PERSONAL"


def test_extract_maps_link_tokens_back():
    sent = []

    def fake_model(text):
        sent.append(text)
        return [{"title": "Backend Dev", "company": "Acme", "location": "Pune", "link": "[L1]"}]

    jobs = extract_with_ai(read_email(RAW), "example", fake_model)
    assert len(jobs) == 1
    assert jobs[0].url == "https://jobs.example/view?id=1&token=PERSONAL"
    assert jobs[0].source == "example" and jobs[0].location == "Pune"
    assert "PERSONAL" not in sent[0]


def test_extract_rejects_invented_or_bad_items():
    def fake_model(text):
        return [
            {"title": "A", "company": "B", "link": "https://evil.example/x"},  # not a token
            {"title": "A", "company": "B", "link": "[L9]"},  # no such link
            {"title": "", "company": "B", "link": "[L1]"},  # no title
            {"title": "A", "company": None, "link": "[L2]"},  # no company
            "not a dict",
        ]

    assert extract_with_ai(read_email(RAW), "example", fake_model) == []
