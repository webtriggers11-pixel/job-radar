from datetime import UTC, datetime

import pytest

from app.llm.client import AllProvidersFailed
from app.llm.extract import make_email_extractor
from app.llm.schemas import ExtractedJob, ExtractOutput
from app.parsers.ai_fallback import extract_with_ai
from app.parsers.base import AlertEmail

EMAIL = AlertEmail(
    message_id="<m1@example.com>",
    sender="alerts@example.com",
    subject="New jobs",
    received_at=datetime(2026, 12, 23, tzinfo=UTC),
    text="Python Developer at Acme, Pune https://jobs.example.com/1?t=secret\n"
    "Contact me@example.com",
    links=["https://jobs.example.com/1?t=secret"],
)


class FakeClient:
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def generate(self, system, user, schema, cls):
        self.prompts.append(user)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply, "groq:m"


def test_extractor_sends_tokens_not_links_and_maps_them_back():
    reply = ExtractOutput(
        jobs=[
            ExtractedJob(title="Python Developer", company="Acme", location="Pune", link="[L1]"),
            ExtractedJob(title="Made up", company="X", location="", link="[L9]"),
        ]
    )
    client = FakeClient(reply)
    jobs = extract_with_ai(EMAIL, "indeed", make_email_extractor(client))
    assert [(j.title, j.url) for j in jobs] == [
        ("Python Developer", "https://jobs.example.com/1?t=secret")
    ]
    prompt = client.prompts[0]
    assert "secret" not in prompt and "me@example.com" not in prompt
    assert "[L1]" in prompt and prompt.startswith("<email>")


def test_extractor_failure_raises_so_the_email_stays():
    client = FakeClient(AllProvidersFailed({"groq": "timeout"}, rate_limited=False))
    with pytest.raises(AllProvidersFailed):
        make_email_extractor(client)("text")
