"""LLM provider abstraction.

LEXAURA commits to Google Gemini (gemini-2.5-flash) as its generation model.
All LLM access goes through the ``LLMProvider`` protocol so the concrete model
can be swapped in exactly one place without touching the generation pipeline,
the grounding layer, or the evaluation harness.

To switch providers (e.g. to Anthropic Claude), implement a new class satisfying
``LLMProvider`` and return it from :func:`get_provider`.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from google import genai
from google.genai import types

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("llm_provider")


@runtime_checkable
class LLMProvider(Protocol):
    """Contract every LLM backend must satisfy.

    Implementations are expected to be synchronous and thread-safe enough to be
    called from a thread-pool executor (the FastAPI layer offloads blocking LLM
    calls so the event loop stays free).
    """

    name: str

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Return a complete answer for the given prompts."""
        ...

    def generate_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        """Yield answer text chunks as they are produced."""
        ...


class GeminiProvider:
    """Google Gemini implementation of :class:`LLMProvider`."""

    def __init__(self, model: str, max_tokens: int, temperature: float) -> None:
        self.name = model
        self._model = model
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not settings.google_api_key:
                raise RuntimeError("GOOGLE_API_KEY is not set. Add it to your .env file.")
            self._client = genai.Client(api_key=settings.google_api_key)
        return self._client

    def _config(self, system_prompt: str) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system_prompt,
            max_output_tokens=self._max_tokens,
            temperature=self._temperature,
        )

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        client = self._get_client()
        response = client.models.generate_content(
            model=self._model,
            contents=user_prompt,
            config=self._config(system_prompt),
        )
        return response.text or ""

    def generate_stream(self, system_prompt: str, user_prompt: str) -> Iterator[str]:
        client = self._get_client()
        for chunk in client.models.generate_content_stream(
            model=self._model,
            contents=user_prompt,
            config=self._config(system_prompt),
        ):
            if chunk.text:
                yield chunk.text


_provider: LLMProvider | None = None


def get_provider() -> LLMProvider:
    """Return the configured LLM provider (singleton).

    Gemini is the committed default. Swap the implementation here to change models.
    """
    global _provider
    if _provider is None:
        logger.info("initializing_llm_provider", model=settings.llm_model)
        _provider = GeminiProvider(
            model=settings.llm_model,
            max_tokens=settings.max_tokens,
            temperature=settings.temperature,
        )
    return _provider
