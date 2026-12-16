"""The Claude provider, the daily cap and the usage meter, with the Anthropic API mocked.

No network call is made: the provider is handed a fake client object that
records the request and returns SDK-shaped responses.
"""

from datetime import date
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from backend.config import settings
from backend.generation import llm_provider
from backend.generation.llm_provider import (
    ANTHROPIC_FALLBACK_BETA,
    AnthropicProvider,
    DailyCap,
    GuardedProvider,
    LLMError,
    LLMResult,
    UsageMeter,
    classify_anthropic_error,
)


def _message(text="An answer [1].", stop_reason="end_turn", model="claude-sonnet-5-5", stop_details=None):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        stop_details=stop_details,
        model=model,
        usage=SimpleNamespace(input_tokens=1200, output_tokens=340),
    )


class _FakeStream:
    def __init__(self, chunks, final):
        self.text_stream = iter(chunks)
        self._final = final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._final


class _FakeMessages:
    def __init__(self, response=None, error=None, chunks=None):
        self.response = response
        self.error = error
        self.chunks = chunks or []
        self.calls = []

    def create(self, **params):
        self.calls.append(params)
        if self.error:
            raise self.error
        return self.response

    def stream(self, **params):
        self.calls.append(params)
        if self.error:
            raise self.error
        return _FakeStream(self.chunks, self.response)


def _client(messages: _FakeMessages):
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def _status_error(cls, status):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status, request=request)
    return cls("boom", response=response, body=None)


# --- request shape -------------------------------------------------------------

def test_request_sends_system_effort_thinking_and_fallbacks():
    messages = _FakeMessages(response=_message())
    provider = AnthropicProvider("claude-sonnet-5-5", 8000, effort="low", client=_client(messages))
    result = provider.generate_result("SYSTEM", "QUESTION")
    params = messages.calls[0]
    assert params["model"] == "claude-sonnet-5-5"
    assert params["max_tokens"] == 8000
    assert params["system"] == "SYSTEM"
    assert params["messages"] == [{"role": "user", "content": "QUESTION"}]
    assert params["output_config"] == {"effort": "low"}
    assert params["thinking"] == {"type": "adaptive"}
    assert params["betas"] == [ANTHROPIC_FALLBACK_BETA] and params["fallbacks"] == "default"
    assert "temperature" not in params
    assert result == LLMResult("An answer [1].", 1200, 340)


def test_thinking_off_and_fallbacks_off():
    messages = _FakeMessages(response=_message())
    provider = AnthropicProvider("claude-sonnet-5-5", 8000, thinking="off", fallbacks="off", client=_client(messages))
    provider.generate("S", "U")
    params = messages.calls[0]
    assert params["thinking"] == {"type": "between_tools"}
    assert "betas" not in params and "fallbacks" not in params


def test_only_text_blocks_reach_the_answer():
    messages = _FakeMessages(response=_message(text="Text only."))
    provider = AnthropicProvider("claude-sonnet-5-5", 8000, client=_client(messages))
    assert provider.generate("S", "U") == "Text only."


def test_refusal_becomes_an_llm_error():
    details = SimpleNamespace(category="cyber")
    messages = _FakeMessages(response=_message(text="", stop_reason="refusal", stop_details=details))
    provider = AnthropicProvider("claude-sonnet-5-5", 8000, client=_client(messages))
    with pytest.raises(LLMError) as info:
        provider.generate_result("S", "U")
    assert "refusal" in str(info.value) and "cyber" in str(info.value)


def test_missing_key_is_an_auth_error(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    provider = AnthropicProvider("claude-sonnet-5-5", 8000)
    with pytest.raises(LLMError) as info:
        provider.generate("S", "U")
    assert info.value.kind == "auth" and "ANTHROPIC_API_KEY" in str(info.value)


# --- streaming -----------------------------------------------------------------

def test_stream_yields_text_and_fills_usage():
    messages = _FakeMessages(response=_message(), chunks=["An ", "answer ", "[1]."])
    provider = AnthropicProvider("claude-sonnet-5-5", 8000, client=_client(messages))
    usage: dict = {}
    assert "".join(provider.generate_stream("S", "U", usage)) == "An answer [1]."
    assert usage == {"input_tokens": 1200, "output_tokens": 340}


def test_stream_error_is_classified():
    messages = _FakeMessages(error=_status_error(anthropic.RateLimitError, 429))
    provider = AnthropicProvider("claude-sonnet-5-5", 8000, client=_client(messages))
    with pytest.raises(LLMError) as info:
        list(provider.generate_stream("S", "U"))
    assert info.value.kind == "rate_limit"


# --- error classification ----------------------------------------------------------

@pytest.mark.parametrize(
    ("cls", "status", "kind"),
    [
        (anthropic.RateLimitError, 429, "rate_limit"),
        (anthropic.AuthenticationError, 401, "auth"),
        (anthropic.PermissionDeniedError, 403, "auth"),
        (anthropic.InternalServerError, 529, "unavailable"),
        (anthropic.BadRequestError, 400, "other"),
    ],
)
def test_status_errors_map_to_kinds(cls, status, kind):
    assert classify_anthropic_error(_status_error(cls, status)).kind == kind


def test_connection_and_timeout_errors():
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    assert classify_anthropic_error(anthropic.APITimeoutError(request=request)).kind == "timeout"
    assert classify_anthropic_error(anthropic.APIConnectionError(request=request)).kind == "unavailable"


# --- provider selection ------------------------------------------------------------

def test_anthropic_is_the_default_provider(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "anthropic_model", "claude-sonnet-5-5")
    provider = llm_provider.build_provider()
    assert isinstance(provider, AnthropicProvider)
    assert llm_provider.active_model_name() == "claude-sonnet-5-5"


def test_gemini_still_selectable(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "google_api_key", "")
    assert isinstance(llm_provider.build_provider(), llm_provider.GeminiProvider)
    assert llm_provider.llm_configured() is False
    assert "GOOGLE_API_KEY" in llm_provider.missing_key_message()


def test_llm_configured_follows_the_anthropic_key(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    assert llm_provider.llm_configured() is False
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    assert llm_provider.llm_configured() is True


def test_judge_model_override(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "judge_model", "claude-haiku-5-5")
    assert llm_provider.judge_model_name() == "claude-haiku-5-5"
    assert llm_provider.build_provider(settings.judge_model).name == "claude-haiku-5-5"


# --- daily cap and meter -----------------------------------------------------------

class _Inner:
    name = "fake"

    def generate_result(self, system_prompt, user_prompt):
        return LLMResult("ok", 100, 20)

    def generate(self, system_prompt, user_prompt):
        return "ok"

    def generate_stream(self, system_prompt, user_prompt, usage=None):
        yield "o"
        yield "k"
        if usage is not None:
            usage.update(input_tokens=50, output_tokens=5)


def test_daily_cap_blocks_after_limit_and_resets_next_day():
    today = [date(2026, 12, 16)]
    cap = DailyCap(2, today=lambda: today[0])
    cap.acquire()
    cap.acquire()
    with pytest.raises(LLMError) as info:
        cap.acquire()
    assert info.value.kind == "rate_limit"
    today[0] = date(2026, 12, 17)
    cap.acquire()
    assert cap.used_today == 1


def test_daily_cap_zero_disables():
    cap = DailyCap(0)
    for _ in range(1000):
        cap.acquire()


def test_guarded_provider_meters_and_caps():
    meter = UsageMeter()
    guarded = GuardedProvider(_Inner(), DailyCap(2), meter)
    assert guarded.generate("S", "U") == "ok"
    assert "".join(guarded.generate_stream("S", "U")) == "ok"
    assert meter.snapshot() == {"calls": 2, "input_tokens": 150, "output_tokens": 25}
    with pytest.raises(LLMError):
        guarded.generate_result("S", "U")
    assert meter.snapshot()["calls"] == 2
