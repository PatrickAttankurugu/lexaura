"""Gemini API call with streaming support."""

import asyncio
from collections.abc import AsyncGenerator
from functools import partial

from google import genai
from google.genai import types

from backend.config import settings
from backend.generation.prompts import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE
from backend.utils.logger import get_logger

logger = get_logger("generator")

_client: genai.Client | None = None

CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "KYC": [
        "kyc", "know your customer", "customer due diligence", "cdd",
        "identification", "verification", "beneficial owner",
        "pep", "politically exposed", "public official",
        "due diligence", "edd", "enhanced due diligence",
    ],
    "AML": [
        "aml", "anti-money laundering", "money laundering", "laundering",
        "ml/tf", "greylist", "grey list", "blacklist", "fatf",
        "compliance framework", "compliance failures",
    ],
    "Reporting": [
        "report", "str", "sar", "ctr", "suspicious transaction",
        "filing", "nfiu", "fic", "threshold",
    ],
    "Sanctions": [
        "sanction", "ofac", "un sanctions", "designated persons",
        "targeted financial sanctions", "proliferation financing",
    ],
    "Digital Identity": [
        "digital identity", "e-kyc", "biometric", "mobile money",
        "virtual asset", "mobile operator",
    ],
    "Credit Risk": [
        "credit risk", "capital requirement", "basel", "provisioning",
    ],
    "Penalties": [
        "penalty", "penalties", "fine", "enforcement", "revocation",
        "non-compliance", "punishment", "imprisonment",
    ],
}


def _get_client() -> genai.Client:
    """Get or create the Gemini client (singleton)."""
    global _client
    if _client is None:
        if not settings.google_api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY is not set. Add it to your .env file."
            )
        _client = genai.Client(api_key=settings.google_api_key)
    return _client


def classify_query(question: str) -> str:
    """Classify a query into a regulatory category based on keywords."""
    question_lower = question.lower()
    best_category = "General"
    best_score = 0
    for category, keywords in CATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in question_lower)
        if score > best_score:
            best_score = score
            best_category = category
    return best_category


def build_context(sources: list[dict]) -> str:
    """Build context string from retrieved source documents."""
    parts = []
    for i, src in enumerate(sources, 1):
        parts.append(
            f"[Source {i}: {src['source_title']} ({src['country']}, {src['year']})]\n"
            f"{src['text']}\n"
        )
    return "\n---\n".join(parts)


def _build_prompt(question: str, sources: list[dict], jurisdiction: str) -> str:
    """Build the user prompt from question, sources, and jurisdiction."""
    context = build_context(sources)
    return USER_PROMPT_TEMPLATE.format(
        question=question, jurisdiction=jurisdiction, context=context
    )


def _generate_sync(user_prompt: str) -> str:
    """Synchronous Gemini call (runs in thread pool to avoid blocking)."""
    client = _get_client()
    response = client.models.generate_content(
        model=settings.llm_model,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            max_output_tokens=settings.max_tokens,
            temperature=settings.temperature,
        ),
    )
    return response.text


async def generate_answer(
    question: str, sources: list[dict], jurisdiction: str = "all"
) -> str:
    """Generate a complete answer using Gemini (non-blocking)."""
    user_prompt = _build_prompt(question, sources, jurisdiction)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, partial(_generate_sync, user_prompt))


async def generate_answer_stream(
    question: str, sources: list[dict], jurisdiction: str = "all"
) -> AsyncGenerator[str, None]:
    """Generate a streaming answer using Gemini (non-blocking)."""
    client = _get_client()
    user_prompt = _build_prompt(question, sources, jurisdiction)

    loop = asyncio.get_running_loop()

    # Run the synchronous streaming iterator in a thread and push chunks
    # through an asyncio.Queue so we don't block the event loop.
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    def _stream_worker() -> None:
        try:
            for chunk in client.models.generate_content_stream(
                model=settings.llm_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    max_output_tokens=settings.max_tokens,
                    temperature=settings.temperature,
                ),
            ):
                if chunk.text:
                    loop.call_soon_threadsafe(queue.put_nowait, chunk.text)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    loop.run_in_executor(None, _stream_worker)

    while True:
        token = await queue.get()
        if token is None:
            break
        yield token
