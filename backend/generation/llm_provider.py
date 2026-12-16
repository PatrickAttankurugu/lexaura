"""LLM provider abstraction.

LEXAURA generates with Claude (Anthropic) by default (``LLM_PROVIDER=anthropic``),
with Google Gemini (``LLM_PROVIDER=gemini``), or with a local model served by
Ollama (``LLM_PROVIDER=ollama``), which costs nothing and needs no key. All LLM
access goes through the ``LLMProvider`` protocol, so the model can be swapped in
this one file without touching the pipeline, the grounding layer or the
evaluation harness.

Every provider returned by :func:`get_provider` is wrapped in a
:class:`GuardedProvider`, which enforces the server-wide daily call cap
(``LLM_DAILY_CAP``) and adds each call's tokens to :data:`USAGE`.

Failures are raised as :class:`LLMError` with a ``kind`` the API layer can act
on. A rate limit, a timeout and a missing key need different responses, and
none of them should reach the user as a blank answer.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol, runtime_checkable

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("llm_provider")


class LLMError(Exception):
    """An LLM call failed. ``kind`` is one of the KINDS below."""

    KINDS = ("rate_limit", "timeout", "auth", "unavailable", "other")

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind if kind in self.KINDS else "other"


@dataclass
class LLMResult:
    """A complete generation with its token usage."""

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


def classify_llm_error(error: Exception) -> LLMError:
    """Map any provider exception onto an :class:`LLMError`."""
    if isinstance(error, LLMError):
        return error
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    text = str(error)
    lowered = text.lower()
    if code == 429 or "resource_exhausted" in lowered or "quota" in lowered or "429" in text:
        return LLMError("rate_limit", text)
    if code in (401, 403) or "api key" in lowered or "api_key" in lowered or "permission" in lowered:
        return LLMError("auth", text)
    if "timeout" in type(error).__name__.lower() or "timed out" in lowered or "deadline" in lowered:
        return LLMError("timeout", text)
    if isinstance(code, int) and code >= 500 or "unavailable" in lowered or "overloaded" in lowered:
        return LLMError("unavailable", text)
    return LLMError("other", text)


@runtime_checkable
class LLMProvider(Protocol):
    """Contract every LLM backend must satisfy.

    Implementations are synchronous; the API layer runs them in worker threads
    so the event loop stays free.
    """

    name: str

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Return a complete answer."""
        ...

    def generate_result(self, system_prompt: str, user_prompt: str) -> LLMResult:
        """Return a complete answer with token usage."""
        ...

    def generate_stream(
        self, system_prompt: str, user_prompt: str, usage: dict | None = None
    ) -> Iterator[str]:
        """Yield answer text chunks. Fills ``usage`` with token counts when given."""
        ...


class GeminiProvider:
    """Google Gemini implementation of :class:`LLMProvider`."""

    def __init__(self, model: str, max_tokens: int, temperature: float) -> None:
        self.name = model
        self._model = model
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            if not settings.google_api_key:
                raise LLMError("auth", "GOOGLE_API_KEY is not set.")
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=settings.google_api_key,
                # v1beta is pinned explicitly: system instructions and thinking
                # config are rejected on the v1 endpoint.
                http_options=types.HttpOptions(
                    api_version="v1beta", timeout=int(settings.llm_timeout_s * 1000)
                ),
            )
        return self._client

    def _config(self, system_prompt: str) -> Any:
        from google.genai import types

        kwargs: dict[str, Any] = {
            "system_instruction": system_prompt,
            "max_output_tokens": self._max_tokens,
            "temperature": self._temperature,
        }
        # Gemini 2.5 "thinking" tokens are billed against max_output_tokens, so a
        # long thought can truncate the visible answer. This task is extraction
        # from supplied passages, not open reasoning, so thinking is turned off
        # for the Flash models (Pro models do not allow a zero budget).
        if "2.5-flash" in self._model:
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        return types.GenerateContentConfig(**kwargs)

    @staticmethod
    def _read_usage(response: Any) -> tuple[int | None, int | None]:
        meta = getattr(response, "usage_metadata", None)
        if meta is None:
            return None, None
        return getattr(meta, "prompt_token_count", None), getattr(meta, "candidates_token_count", None)

    def generate_result(self, system_prompt: str, user_prompt: str) -> LLMResult:
        last_error: LLMError | None = None
        # One retry for transient failures. A rate limit is not retried: on the
        # free tier it is a daily quota and will not clear in seconds.
        for attempt in range(2):
            try:
                response = self._get_client().models.generate_content(
                    model=self._model, contents=user_prompt, config=self._config(system_prompt)
                )
                input_tokens, output_tokens = self._read_usage(response)
                return LLMResult(response.text or "", input_tokens, output_tokens)
            except Exception as e:
                last_error = classify_llm_error(e)
                if last_error.kind in ("unavailable", "timeout") and attempt == 0:
                    logger.warning("llm_transient_error_retrying", kind=last_error.kind)
                    time.sleep(1.5)
                    continue
                raise last_error from e
        raise last_error or LLMError("other", "generation failed")

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.generate_result(system_prompt, user_prompt).text

    def generate_stream(
        self, system_prompt: str, user_prompt: str, usage: dict | None = None
    ) -> Iterator[str]:
        try:
            stream = self._get_client().models.generate_content_stream(
                model=self._model, contents=user_prompt, config=self._config(system_prompt)
            )
            for chunk in stream:
                if usage is not None:
                    input_tokens, output_tokens = self._read_usage(chunk)
                    if input_tokens is not None:
                        usage["input_tokens"] = input_tokens
                    if output_tokens is not None:
                        usage["output_tokens"] = output_tokens
                if chunk.text:
                    yield chunk.text
        except Exception as e:
            raise classify_llm_error(e) from e


# Server-side refusal fallback. With fallbacks="default" a policy decline is
# re-run on a fallback model chosen by the API, inside the same call.
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def classify_anthropic_error(error: Exception) -> LLMError:
    """Map an Anthropic SDK exception onto an :class:`LLMError`, most specific first."""
    try:
        import anthropic
    except ImportError:  # pragma: no cover - the SDK is a runtime dependency
        return classify_llm_error(error)
    if isinstance(error, LLMError):
        return error
    text = str(error)
    if isinstance(error, anthropic.RateLimitError):
        return LLMError("rate_limit", text)
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return LLMError("auth", text)
    if isinstance(error, anthropic.APITimeoutError):
        return LLMError("timeout", text)
    if isinstance(error, anthropic.APIConnectionError):
        return LLMError("unavailable", text)
    if isinstance(error, anthropic.InternalServerError):
        return LLMError("unavailable", text)
    if isinstance(error, anthropic.APIStatusError):
        # Errors inside a stream arrive as a plain APIStatusError: use the type.
        kind = getattr(error, "type", None) or ""
        if kind == "rate_limit_error":
            return LLMError("rate_limit", text)
        if kind in ("overloaded_error", "api_error"):
            return LLMError("unavailable", text)
        if kind in ("authentication_error", "permission_error"):
            return LLMError("auth", text)
        return LLMError("other", text)
    return classify_llm_error(error)


class AnthropicProvider:
    """Claude implementation of :class:`LLMProvider`, through the official SDK."""

    def __init__(
        self,
        model: str,
        max_tokens: int,
        effort: str = "low",
        thinking: str = "adaptive",
        fallbacks: str = "default",
        client: Any = None,
    ) -> None:
        self.name = model
        self._model = model
        self._max_tokens = max_tokens
        self._effort = effort
        self._thinking = thinking
        self._fallbacks = fallbacks
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            if not settings.anthropic_api_key:
                raise LLMError("auth", "ANTHROPIC_API_KEY is not set.")
            import anthropic

            # The SDK retries connection errors, 429 and 5xx itself (twice by default).
            self._client = anthropic.Anthropic(
                api_key=settings.anthropic_api_key, timeout=settings.llm_timeout_s, max_retries=2
            )
        return self._client

    def _params(self, system_prompt: str, user_prompt: str) -> dict:
        # No temperature: current Claude models reject non-default sampling values.
        params: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
            "output_config": {"effort": self._effort},
            "thinking": {"type": "between_tools"} if self._thinking == "off" else {"type": "adaptive"},
        }
        if self._fallbacks == "default":
            params["betas"] = [ANTHROPIC_FALLBACK_BETA]
            params["fallbacks"] = "default"
        return params

    @staticmethod
    def _text(message: Any) -> str:
        return "".join(block.text for block in message.content if getattr(block, "type", None) == "text")

    def _check(self, message: Any) -> None:
        stop = getattr(message, "stop_reason", None)
        if stop == "refusal":
            details = getattr(message, "stop_details", None)
            category = getattr(details, "category", None) if details is not None else None
            raise LLMError("other", f"Claude declined to answer (refusal, category {category}).")
        if stop == "max_tokens":
            logger.warning("llm_output_truncated", model=self._model, max_tokens=self._max_tokens)
        served = getattr(message, "model", None)
        if served and served != self._model:
            logger.warning("llm_served_by_fallback", requested=self._model, served=served)

    @staticmethod
    def _usage(message: Any) -> tuple[int | None, int | None]:
        usage = getattr(message, "usage", None)
        if usage is None:
            return None, None
        return getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)

    def generate_result(self, system_prompt: str, user_prompt: str) -> LLMResult:
        try:
            message = self._get_client().beta.messages.create(**self._params(system_prompt, user_prompt))
        except LLMError:
            raise
        except Exception as e:
            raise classify_anthropic_error(e) from e
        self._check(message)
        input_tokens, output_tokens = self._usage(message)
        return LLMResult(self._text(message), input_tokens, output_tokens)

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.generate_result(system_prompt, user_prompt).text

    def generate_stream(
        self, system_prompt: str, user_prompt: str, usage: dict | None = None
    ) -> Iterator[str]:
        try:
            with self._get_client().beta.messages.stream(**self._params(system_prompt, user_prompt)) as stream:
                for text in stream.text_stream:
                    if text:
                        yield text
                message = stream.get_final_message()
        except LLMError:
            raise
        except Exception as e:
            raise classify_anthropic_error(e) from e
        if usage is not None:
            input_tokens, output_tokens = self._usage(message)
            usage["input_tokens"] = input_tokens
            usage["output_tokens"] = output_tokens
        self._check(message)


class OllamaProvider:
    """A local model served by Ollama (https://ollama.com), over its HTTP API.

    Free and private: nothing leaves the machine. On a laptop CPU a 4B model
    takes tens of seconds per answer, so this suits evaluation runs and
    offline demos more than a public site.
    """

    def __init__(self, model: str, base_url: str, max_tokens: int, temperature: float) -> None:
        self.name = f"ollama/{model}"
        self._model = model
        self._url = base_url.rstrip("/") + "/api/chat"
        self._max_tokens = max_tokens
        self._temperature = temperature

    def _body(self, system_prompt: str, user_prompt: str, stream: bool) -> dict:
        return {
            "model": self._model,
            "stream": stream,
            # Reasoning models would spend the output budget thinking; this task
            # is extraction from supplied passages.
            "think": False,
            "options": {"temperature": self._temperature, "num_predict": self._max_tokens, "num_ctx": 8192},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

    @staticmethod
    def _raise_for(response: Any) -> None:
        if response.status_code >= 400:
            detail = response.text[:300]
            kind = "unavailable" if response.status_code >= 500 else "other"
            raise LLMError(kind, f"Ollama returned {response.status_code}: {detail}")

    def generate_result(self, system_prompt: str, user_prompt: str) -> LLMResult:
        import httpx

        try:
            response = httpx.post(
                self._url, json=self._body(system_prompt, user_prompt, False), timeout=settings.llm_timeout_s
            )
        except httpx.TimeoutException as e:
            raise LLMError("timeout", f"Ollama timed out: {e}") from e
        except httpx.HTTPError as e:
            raise LLMError("unavailable", f"Ollama is not reachable at {self._url}: {e}") from e
        self._raise_for(response)
        data = response.json()
        return LLMResult(
            (data.get("message") or {}).get("content", ""),
            data.get("prompt_eval_count"),
            data.get("eval_count"),
        )

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.generate_result(system_prompt, user_prompt).text

    def generate_stream(
        self, system_prompt: str, user_prompt: str, usage: dict | None = None
    ) -> Iterator[str]:
        import httpx

        try:
            with httpx.stream(
                "POST", self._url, json=self._body(system_prompt, user_prompt, True), timeout=settings.llm_timeout_s
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    self._raise_for(response)
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    text = (data.get("message") or {}).get("content", "")
                    if text:
                        yield text
                    if data.get("done") and usage is not None:
                        usage["input_tokens"] = data.get("prompt_eval_count")
                        usage["output_tokens"] = data.get("eval_count")
        except LLMError:
            raise
        except httpx.TimeoutException as e:
            raise LLMError("timeout", f"Ollama timed out: {e}") from e
        except httpx.HTTPError as e:
            raise LLMError("unavailable", f"Ollama is not reachable at {self._url}: {e}") from e


# --- Guard: daily cap and usage meter ---------------------------------------------

class DailyCap:
    """A server-wide limit on LLM calls per UTC day. ``limit`` 0 disables it.

    In-process: each worker has its own count, so with N workers the real
    ceiling is N times the limit. The deployed app runs one worker.
    """

    def __init__(self, limit: int, today: Callable[[], date] | None = None) -> None:
        self.limit = limit
        self._today = today or (lambda: datetime.now(UTC).date())
        self._day = self._today()
        self._count = 0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        """Count one call, or raise ``LLMError("rate_limit")`` when the cap is reached."""
        with self._lock:
            day = self._today()
            if day != self._day:
                self._day, self._count = day, 0
            if self.limit > 0 and self._count >= self.limit:
                raise LLMError(
                    "rate_limit",
                    "The daily limit of language model calls for this demo has been reached. It resets at midnight UTC.",
                )
            self._count += 1

    @property
    def used_today(self) -> int:
        with self._lock:
            return self._count if self._day == self._today() else 0


class UsageMeter:
    """Running totals of LLM calls and tokens in this process (the eval reads them for cost)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.calls = 0
            self.input_tokens = 0
            self.output_tokens = 0

    def record(self, input_tokens: int | None, output_tokens: int | None) -> None:
        with self._lock:
            self.calls += 1
            self.input_tokens += input_tokens or 0
            self.output_tokens += output_tokens or 0

    def add(self, calls: int, input_tokens: int, output_tokens: int) -> None:
        """Add totals carried over from an earlier, interrupted run."""
        with self._lock:
            self.calls += calls
            self.input_tokens += input_tokens
            self.output_tokens += output_tokens

    def snapshot(self) -> dict:
        with self._lock:
            return {"calls": self.calls, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


USAGE = UsageMeter()


class GuardedProvider:
    """Wraps a provider: checks the daily cap before each call, meters tokens after."""

    def __init__(self, inner: LLMProvider, cap: DailyCap, meter: UsageMeter = USAGE) -> None:
        self.inner = inner
        self.name = inner.name
        self.cap = cap
        self._meter = meter

    def generate_result(self, system_prompt: str, user_prompt: str) -> LLMResult:
        self.cap.acquire()
        result = self.inner.generate_result(system_prompt, user_prompt)
        self._meter.record(result.input_tokens, result.output_tokens)
        return result

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return self.generate_result(system_prompt, user_prompt).text

    def generate_stream(
        self, system_prompt: str, user_prompt: str, usage: dict | None = None
    ) -> Iterator[str]:
        self.cap.acquire()
        counts: dict = usage if usage is not None else {}
        try:
            yield from self.inner.generate_stream(system_prompt, user_prompt, counts)
        finally:
            if counts:
                self._meter.record(counts.get("input_tokens"), counts.get("output_tokens"))


_provider: GuardedProvider | None = None
_judge_provider: GuardedProvider | None = None


def build_provider(model: str | None = None) -> LLMProvider:
    """Construct the provider named by ``LLM_PROVIDER``; ``model`` overrides its model."""
    if settings.llm_provider == "ollama":
        return OllamaProvider(
            model=model or settings.ollama_model,
            base_url=settings.ollama_base_url,
            max_tokens=settings.max_tokens,
            temperature=settings.temperature,
        )
    if settings.llm_provider == "gemini":
        return GeminiProvider(
            model=model or settings.llm_model,
            max_tokens=settings.max_tokens,
            temperature=settings.temperature,
        )
    return AnthropicProvider(
        model=model or settings.anthropic_model,
        max_tokens=settings.anthropic_max_tokens,
        effort=settings.anthropic_effort,
        thinking=settings.anthropic_thinking,
        fallbacks=settings.anthropic_fallbacks,
    )


def get_provider() -> GuardedProvider:
    """Return the configured LLM provider (singleton), behind the daily cap."""
    global _provider
    if _provider is None:
        _provider = GuardedProvider(build_provider(), DailyCap(settings.llm_daily_cap))
        logger.info("initializing_llm_provider", provider=settings.llm_provider, model=_provider.name)
    return _provider


def get_judge_provider() -> GuardedProvider:
    """The evaluation judge: the generator's provider, or ``JUDGE_MODEL`` when set.

    It shares the generator's daily cap, so judge calls count against it too.
    """
    global _judge_provider
    if not settings.judge_model:
        return get_provider()
    if _judge_provider is None:
        _judge_provider = GuardedProvider(build_provider(settings.judge_model), get_provider().cap)
    return _judge_provider


def active_model_name() -> str:
    """The model name reported in responses, health and the scorecard."""
    if settings.llm_provider == "ollama":
        return f"ollama/{settings.ollama_model}"
    if settings.llm_provider == "gemini":
        return settings.llm_model
    return settings.anthropic_model


def judge_model_name() -> str:
    """The model the evaluation judge runs on."""
    if settings.judge_model:
        return f"ollama/{settings.judge_model}" if settings.llm_provider == "ollama" else settings.judge_model
    return active_model_name()


def missing_key_message() -> str:
    """The error text when the configured provider has no key."""
    if settings.llm_provider == "gemini":
        return "GOOGLE_API_KEY is not set."
    return "ANTHROPIC_API_KEY is not set."


def llm_configured() -> bool:
    """True when the provider can be called: an API key for Claude or Gemini, always for Ollama.

    The key and the Ollama server are not checked here; a failed call becomes
    an extractive answer.
    """
    if settings.llm_provider == "ollama":
        return True
    if settings.llm_provider == "gemini":
        return bool(settings.google_api_key)
    return bool(settings.anthropic_api_key)
