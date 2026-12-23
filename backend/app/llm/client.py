"""Groq first, Gemini as fallback. See TDD section 9.

- Temperature 0, JSON output, checked with Pydantic.
- Invalid JSON: retry once on the same provider, then use the other one.
- Rate limit, timeout or other error: use the other provider.
- If both fail, raise AllProvidersFailed. The caller leaves the job as `new`.

Plain httpx, no SDKs. Error messages never contain keys or request bodies.
"""

import json
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings

logger = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT = httpx.Timeout(90.0, connect=20.0)  # this network can take ~15 s to connect
DEFAULT_COOLDOWN = 60.0
MAX_WAIT = 65.0  # wait for a per-minute limit to clear, but not for a daily one


class LLMError(Exception):
    pass


class RateLimited(LLMError):
    def __init__(self, provider: str, retry_after: float | None) -> None:
        super().__init__(f"{provider}: rate limited")
        self.retry_after = retry_after


class InvalidOutput(LLMError):
    pass


class ProviderError(LLMError):
    pass


class AllProvidersFailed(LLMError):
    def __init__(self, errors: dict[str, str], rate_limited: bool) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()) or "no provider")
        self.errors, self.rate_limited = errors, rate_limited


class Provider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str: ...


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers.get("retry-after", ""))
    except ValueError:
        return None


def _error_message(response: httpx.Response) -> str:
    try:
        message = response.json().get("error", {}).get("message", "")
    except (ValueError, AttributeError):
        message = ""
    return f"HTTP {response.status_code} {str(message)[:200]}".strip()


def _post(http: httpx.Client, name: str, url: str, **kwargs: Any) -> dict[str, Any]:
    try:
        response = http.post(url, timeout=TIMEOUT, **kwargs)
    except httpx.TimeoutException as exc:
        raise ProviderError(f"{name}: timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError(f"{name}: {type(exc).__name__}") from exc
    if response.status_code == 429:
        raise RateLimited(name, _retry_after(response))
    if response.status_code == 400 and "json" in _error_message(response).lower():
        raise InvalidOutput(f"{name}: {_error_message(response)}")
    if response.status_code >= 400:
        raise ProviderError(f"{name}: {_error_message(response)}")
    try:
        return response.json()
    except ValueError as exc:
        raise ProviderError(f"{name}: response is not JSON") from exc


class GroqProvider:
    name = "groq"

    def __init__(self, http: httpx.Client, api_key: str, model: str) -> None:
        self.http, self.api_key, self.model = http, api_key, model

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "max_completion_tokens": 4000,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "result", "strict": True, "schema": schema},
            },
        }
        if self.model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"
            body["include_reasoning"] = False
        data = _post(
            self.http,
            self.name,
            GROQ_URL,
            json=body,
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise InvalidOutput("groq: no message in response") from exc


class GeminiProvider:
    name = "gemini"

    def __init__(self, http: httpx.Client, api_key: str, model: str) -> None:
        self.http, self.api_key, self.model = http, api_key, model

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 8192,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
            },
        }
        data = _post(
            self.http,
            self.name,
            GEMINI_URL.format(model=self.model),
            json=body,
            headers={"x-goog-api-key": self.api_key},
        )
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise InvalidOutput(f"gemini: {reason}")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            raise InvalidOutput(f"gemini: empty ({candidates[0].get('finishReason')})")
        return text


def parse_output[T: BaseModel](text: str, model_cls: type[T]) -> T:
    try:
        return model_cls.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise InvalidOutput(f"invalid output: {type(exc).__name__}") from exc


class LLMClient:
    """Tries each provider in order. Keeps per-provider pacing and cooldowns for one run."""

    def __init__(
        self,
        providers: list[Provider],
        min_interval: float = 0.0,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.providers = providers
        self.min_interval = min_interval
        self.sleep = sleep or time.sleep
        self.clock = clock or time.monotonic
        self._last_call: dict[str, float] = {}
        self._cooldown_until: dict[str, float] = {}

    def _pace(self, provider: Provider) -> None:
        last = self._last_call.get(provider.name)
        if last is not None:
            wait = self.min_interval - (self.clock() - last)
            if wait > 0:
                self.sleep(wait)
        self._last_call[provider.name] = self.clock()

    def _try(
        self, provider: Provider, system: str, user: str, schema: dict[str, Any], cls: type[Any]
    ) -> Any:
        """Two attempts on invalid output; other errors go straight up."""
        for attempt in (1, 2):
            self._pace(provider)
            try:
                return parse_output(provider.complete(system, user, schema), cls)
            except InvalidOutput:
                if attempt == 2:
                    raise
                logger.info("%s gave invalid output; retrying once", provider.name)

    def generate[T: BaseModel](
        self, system: str, user: str, schema: dict[str, Any], cls: type[T]
    ) -> tuple[T, str]:
        """Returns (validated output, "provider:model")."""
        for round_ in (1, 2):
            errors: dict[str, str] = {}
            limited = 0
            for provider in self.providers:
                until = self._cooldown_until.get(provider.name, 0.0)
                if until > self.clock():
                    errors[provider.name] = "rate limited (cooling down)"
                    limited += 1
                    continue
                try:
                    result = self._try(provider, system, user, schema, cls)
                    return result, f"{provider.name}:{provider.model}"
                except RateLimited as exc:
                    wait = exc.retry_after if exc.retry_after is not None else DEFAULT_COOLDOWN
                    self._cooldown_until[provider.name] = self.clock() + wait
                    errors[provider.name] = "rate limited"
                    limited += 1
                except LLMError as exc:
                    errors[provider.name] = str(exc)
                logger.warning("AI provider %s failed: %s", provider.name, errors[provider.name])
            all_limited = bool(self.providers) and limited == len(self.providers)
            if round_ == 1 and all_limited:
                soonest = min(self._cooldown_until.values()) - self.clock()
                if soonest <= MAX_WAIT:
                    self.sleep(max(soonest, 0.0))
                    continue
            raise AllProvidersFailed(errors, rate_limited=all_limited)


def build_client(
    settings: Settings, http: httpx.Client, min_interval: float = 0.0
) -> LLMClient | None:
    """Groq then Gemini, using whichever has a key and a model set. None if neither."""
    providers: list[Provider] = []
    if settings.groq_api_key and settings.groq_model:
        providers.append(
            GroqProvider(http, settings.groq_api_key.get_secret_value(), settings.groq_model)
        )
    if settings.gemini_api_key and settings.gemini_model:
        providers.append(
            GeminiProvider(http, settings.gemini_api_key.get_secret_value(), settings.gemini_model)
        )
    return LLMClient(providers, min_interval) if providers else None
