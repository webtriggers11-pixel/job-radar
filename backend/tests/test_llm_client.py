import json

import httpx
import pytest
from pydantic import BaseModel

from app.llm.client import (
    AllProvidersFailed,
    GeminiProvider,
    GroqProvider,
    InvalidOutput,
    LLMClient,
    ProviderError,
    RateLimited,
)

SCHEMA = {"type": "object"}


class Out(BaseModel):
    answer: int


class FakeProvider:
    """Returns or raises the queued items in order."""

    def __init__(self, name, *replies):
        self.name, self.model, self.replies, self.calls = name, f"{name}-model", list(replies), 0

    def complete(self, system, user, schema):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeClock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(round(seconds, 2))
        self.now += seconds


def make(*providers, min_interval=0.0):
    clock = FakeClock()
    return LLMClient(list(providers), min_interval, sleep=clock.sleep, clock=clock), clock


def test_success_on_first_provider():
    groq = FakeProvider("groq", '{"answer": 4}')
    gemini = FakeProvider("gemini")
    client, _ = make(groq, gemini)
    out, model = client.generate("s", "u", SCHEMA, Out)
    assert out.answer == 4
    assert model == "groq:groq-model"
    assert gemini.calls == 0


def test_invalid_json_is_retried_once_on_the_same_provider():
    groq = FakeProvider("groq", "not json", '{"answer": 4}')
    client, _ = make(groq, FakeProvider("gemini"))
    out, model = client.generate("s", "u", SCHEMA, Out)
    assert (out.answer, model, groq.calls) == (4, "groq:groq-model", 2)


def test_second_invalid_result_uses_the_other_provider():
    groq = FakeProvider("groq", "nope", '{"answer": "four"}')
    gemini = FakeProvider("gemini", '{"answer": 4}')
    client, _ = make(groq, gemini)
    out, model = client.generate("s", "u", SCHEMA, Out)
    assert (out.answer, model, groq.calls, gemini.calls) == (4, "gemini:gemini-model", 2, 1)


@pytest.mark.parametrize(
    "error", [RateLimited("groq", 30), ProviderError("groq: timeout"), ProviderError("HTTP 500")]
)
def test_rate_limit_timeout_or_error_uses_the_other_provider(error):
    groq = FakeProvider("groq", error)
    gemini = FakeProvider("gemini", '{"answer": 4}')
    client, _ = make(groq, gemini)
    _, model = client.generate("s", "u", SCHEMA, Out)
    assert model == "gemini:gemini-model"
    assert groq.calls == 1  # no retry on the same provider


def test_both_fail():
    client, _ = make(
        FakeProvider("groq", ProviderError("groq: timeout")),
        FakeProvider("gemini", InvalidOutput("x"), InvalidOutput("y")),
    )
    with pytest.raises(AllProvidersFailed) as info:
        client.generate("s", "u", SCHEMA, Out)
    assert info.value.rate_limited is False
    assert set(info.value.errors) == {"groq", "gemini"}


def test_rate_limited_provider_is_skipped_while_cooling_down():
    groq = FakeProvider("groq", RateLimited("groq", 600))
    gemini = FakeProvider("gemini", '{"answer": 1}', '{"answer": 2}')
    client, _ = make(groq, gemini)
    client.generate("s", "u", SCHEMA, Out)
    out, _ = client.generate("s", "u", SCHEMA, Out)
    assert out.answer == 2
    assert groq.calls == 1


def test_short_rate_limit_on_all_providers_waits_and_retries():
    groq = FakeProvider("groq", RateLimited("groq", 20), '{"answer": 4}')
    gemini = FakeProvider("gemini", RateLimited("gemini", 40))
    client, clock = make(groq, gemini)
    out, model = client.generate("s", "u", SCHEMA, Out)
    assert (out.answer, model) == (4, "groq:groq-model")
    assert clock.slept == [20.0]


def test_long_rate_limit_on_all_providers_gives_up():
    client, clock = make(
        FakeProvider("groq", RateLimited("groq", 3600)),
        FakeProvider("gemini", RateLimited("gemini", None), RateLimited("gemini", None)),
    )
    with pytest.raises(AllProvidersFailed) as info:
        client.generate("s", "u", SCHEMA, Out)
    assert info.value.rate_limited is True
    assert clock.slept == [60.0]  # no retry-after header: waited the 60 s default once


def test_calls_to_one_provider_are_paced():
    groq = FakeProvider("groq", '{"answer": 1}', '{"answer": 2}')
    client, clock = make(groq, min_interval=8)
    client.generate("s", "u", SCHEMA, Out)
    clock.now += 3
    client.generate("s", "u", SCHEMA, Out)
    assert clock.slept == [5.0]


def test_no_providers():
    client, _ = make()
    with pytest.raises(AllProvidersFailed):
        client.generate("s", "u", SCHEMA, Out)


# ------------------------------------------------------------ HTTP shapes


def http_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_groq_request_and_response():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"answer": 4}'}}]})

    with http_client(handler) as http:
        text = GroqProvider(http, "test-key", "openai/gpt-oss-20b").complete("sys", "usr", SCHEMA)
    assert text == '{"answer": 4}'
    assert seen["auth"] == "Bearer test-key"
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    body = seen["body"]
    assert body["temperature"] == 0
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["reasoning_effort"] == "low"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_groq_other_models_get_no_reasoning_options():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    with http_client(handler) as http:
        GroqProvider(http, "k", "llama-3.3-70b-versatile").complete("s", "u", SCHEMA)
    assert "reasoning_effort" not in seen["body"]


def test_gemini_request_and_response():
    seen = {}

    def handler(request):
        seen["key"] = request.headers["x-goog-api-key"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        parts = [{"text": "thinking...", "thought": True}, {"text": '{"answer": 4}'}]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    with http_client(handler) as http:
        text = GeminiProvider(http, "test-key", "gemini-x").complete("sys", "usr", SCHEMA)
    assert text == '{"answer": 4}'
    assert seen["key"] == "test-key"
    assert "key=" not in seen["url"]  # key in a header, never in the URL
    assert seen["url"].endswith("/v1beta/models/gemini-x:generateContent")
    config = seen["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"] == SCHEMA
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"


def test_gemini_blocked_prompt_is_invalid_output():
    def handler(request):
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with http_client(handler) as http, pytest.raises(InvalidOutput, match="SAFETY"):
        GeminiProvider(http, "k", "m").complete("s", "u", SCHEMA)


@pytest.mark.parametrize(
    ("status", "body", "headers", "error"),
    [
        (429, {}, {"retry-after": "7"}, RateLimited),
        (400, {"error": {"message": "Failed to generate JSON"}}, {}, InvalidOutput),
        (401, {"error": {"message": "Invalid API Key"}}, {}, ProviderError),
        (503, {}, {}, ProviderError),
    ],
)
def test_http_errors(status, body, headers, error):
    def handler(request):
        return httpx.Response(status, json=body, headers=headers)

    with http_client(handler) as http, pytest.raises(error) as info:
        GroqProvider(http, "secret-key", "m").complete("s", "u", SCHEMA)
    assert "secret-key" not in str(info.value)
    if error is RateLimited:
        assert info.value.retry_after == 7


def test_timeout_is_a_provider_error():
    def handler(request):
        raise httpx.ConnectTimeout("slow")

    with http_client(handler) as http, pytest.raises(ProviderError, match="timeout"):
        GeminiProvider(http, "k", "m").complete("s", "u", SCHEMA)
