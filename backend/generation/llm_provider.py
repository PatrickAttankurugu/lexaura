"""LLM provider abstraction.

LEXAURA generates with Google Gemini by default, or with a local model served
by Ollama (``LLM_PROVIDER=ollama``), which costs nothing and needs no key. All
LLM access goes through the ``LLMProvider`` protocol, so the model can be
swapped in this one file without touching the pipeline, the grounding layer or
the evaluation harness.

Failures are raised as :class:`LLMError` with a ``kind`` the API layer can act
on. A rate limit, a timeout and a missing key need different responses, and
none of them should reach the user as a blank answer.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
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


_provider: LLMProvider | None = None


def build_provider() -> LLMProvider:
    """Construct the provider named by ``LLM_PROVIDER``."""
    if settings.llm_provider == "ollama":
        return OllamaProvider(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            max_tokens=settings.max_tokens,
            temperature=settings.temperature,
        )
    return GeminiProvider(
        model=settings.llm_model,
        max_tokens=settings.max_tokens,
        temperature=settings.temperature,
    )


def get_provider() -> LLMProvider:
    """Return the configured LLM provider (singleton)."""
    global _provider
    if _provider is None:
        _provider = build_provider()
        logger.info("initializing_llm_provider", provider=settings.llm_provider, model=_provider.name)
    return _provider


def active_model_name() -> str:
    """The model name reported in responses, health and the scorecard."""
    if settings.llm_provider == "ollama":
        return f"ollama/{settings.ollama_model}"
    return settings.llm_model


def llm_configured() -> bool:
    """True when the provider can be called: an API key for Gemini, always for Ollama.

    The key and the Ollama server are not checked here; a failed call becomes
    an extractive answer.
    """
    if settings.llm_provider == "ollama":
        return True
    return bool(settings.google_api_key)
