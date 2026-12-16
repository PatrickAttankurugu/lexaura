"""The answer pipeline shared by every entry point.

REST (``/api/query``), SSE (``/api/query/stream``), comparison, the MCP server
and the evaluation harness all run the same stages through this module, so a
number on the scorecard describes the code a user actually hits:

    retrieve (dense + BM25 -> RRF -> cross-encoder)
      -> abstain if nothing is relevant
      -> generate (or quote passages if the LLM is unavailable)
      -> verify (citations + grounding) -> confidence
"""

from __future__ import annotations

import asyncio
import time

from backend.config import settings
from backend.generation.citations import analyze_citations
from backend.generation.generator import (
    build_abstention_answer,
    build_extractive_answer,
    classify_query,
    classify_risk,
    compute_confidence,
    generate_answer,
    generate_follow_ups,
)
from backend.generation.grounding import verify_grounding
from backend.generation.llm_provider import (
    LLMError,
    active_model_name,
    classify_llm_error,
    llm_configured,
    missing_key_message,
)
from backend.generation.prompts import UPLOAD_SYSTEM_PROMPT
from backend.retrieval.retriever import RetrievalResult, SearchIndex, aretrieve_full
from backend.utils.logger import get_logger

logger = get_logger("pipeline")

# User-facing reasons for the extractive fallback, by LLM error kind.
FALLBACK_REASONS = {
    "rate_limit": "the model's request quota is used up for now",
    "timeout": "the model took too long to respond",
    "auth": "no model API key is configured on this server",
    "unavailable": "the model service is temporarily unavailable",
    "other": "the model returned an error",
}


# Verification fields for answers that are not model-written.
UNVERIFIED: dict = {"grounding": None, "citations": None, "confidence": None}


def format_source(src: dict, include_full_context: bool = False) -> dict:
    """Shape one retrieved passage for the API response."""
    url = src.get("url") or ""
    return {
        "title": src["source_title"],
        "body": src["regulatory_body"],
        "country": src["country"],
        "year": src["year"],
        "snippet": " ".join(src["text"][:320].split()),
        "relevance_score": src.get("relevance_score", 0.0),
        "provenance": src.get("provenance", "official_document"),
        "page": src.get("page"),
        "section": src.get("section"),
        "url": url if url.startswith("http") else None,
        "full_text": src["text"] if include_full_context else None,
    }


def describe_question(question: str) -> dict:
    """Cheap keyword labels available before generation starts."""
    category = classify_query(question)
    return {
        "category": category,
        "risk_level": classify_risk(question),
        "follow_up_questions": generate_follow_ups(question, category),
    }


def abstention_payload(retrieval: RetrievalResult, scope: str = "corpus") -> dict:
    """The answer fields for a question the corpus cannot answer."""
    return {
        "answer": build_abstention_answer(retrieval.top_score, settings.abstain_threshold, scope),
        "answer_mode": "abstained",
        "notice": "No sufficiently relevant passage was found, so no answer was generated.",
    }


def fallback_payload(question: str, sources: list[dict], error: LLMError) -> dict:
    """The answer fields when the LLM failed: quote the passages instead."""
    reason = FALLBACK_REASONS.get(error.kind, FALLBACK_REASONS["other"])
    return {
        "answer": build_extractive_answer(question, sources, reason),
        "answer_mode": "extractive",
        "notice": f"Extractive answer: {reason}.",
    }


def verify_answer(question: str, answer: str, sources: list[dict], jurisdiction: str) -> dict:
    """Citation analysis, grounding and confidence for a finished answer (blocking)."""
    grounding = verify_grounding(answer, sources)
    return {
        "grounding": grounding,
        "citations": analyze_citations(answer, len(sources)),
        "confidence": compute_confidence(
            question, sources, answer, jurisdiction, groundedness=grounding["score"]
        ),
    }


async def answer_question(
    question: str,
    jurisdiction: str = "all",
    top_k: int = 5,
    *,
    include_trace: bool = False,
    include_full_context: bool = False,
    index: SearchIndex | None = None,
) -> dict:
    """Run the whole pipeline and return a ``QueryResponse``-shaped dict.

    Never raises for an LLM failure: the answer degrades to an extractive one.
    Returns ``sources == []`` only when the corpus holds nothing at all for the
    filter, which the API layer turns into a 404.

    ``index`` is None for the regulatory corpus. Upload mode passes the
    visitor's session index; the stages are identical, only the prompt and the
    abstention wording change.
    """
    start = time.perf_counter()
    scope = "corpus" if index is None else "upload"
    retrieval = await aretrieve_full(question, jurisdiction, top_k, with_trace=include_trace, index=index)
    sources = retrieval.sources
    timings = dict(retrieval.timings_ms)
    result: dict = {
        "sources": [format_source(s, include_full_context) for s in sources],
        "jurisdiction_filter": jurisdiction,
        "trace": retrieval.trace,
        "usage": None,
        "cached": False,
        "notice": None,
        **describe_question(question),
    }

    if not sources:
        result.update(answer="", answer_mode="abstained", timings_ms=timings, processing_time_ms=0)
        return result

    if retrieval.abstain:
        result.update(abstention_payload(retrieval, scope))
        result.update(UNVERIFIED, follow_up_questions=[])
    else:
        t0 = time.perf_counter()
        try:
            if not llm_configured():
                raise LLMError("auth", missing_key_message())
            system_prompt = UPLOAD_SYSTEM_PROMPT if index is not None else None
            generated = await generate_answer(question, sources, jurisdiction, system_prompt)
            result.update(answer=generated.text, answer_mode="generated")
            result["usage"] = {
                "model": active_model_name(),
                "input_tokens": generated.input_tokens,
                "output_tokens": generated.output_tokens,
            }
        except Exception as e:  # noqa: BLE001 - every failure degrades to extractive
            error = classify_llm_error(e)
            logger.warning("generation_failed_using_extractive", kind=error.kind, error=str(error)[:200])
            result.update(fallback_payload(question, sources, error))
        timings["generate_ms"] = int((time.perf_counter() - t0) * 1000)

        if result["answer_mode"] == "generated":
            t0 = time.perf_counter()
            result.update(
                await asyncio.to_thread(verify_answer, question, result["answer"], sources, jurisdiction)
            )
            timings["verify_ms"] = int((time.perf_counter() - t0) * 1000)
        else:
            # An extractive answer is quotation, so there is nothing to verify.
            result.update(UNVERIFIED)

    result["timings_ms"] = timings
    result["processing_time_ms"] = int((time.perf_counter() - start) * 1000)
    logger.info(
        "query_completed",
        question=question[:80],
        jurisdiction=jurisdiction,
        answer_mode=result["answer_mode"],
        sources=len(sources),
        groundedness=(result.get("grounding") or {}).get("score"),
        processing_time_ms=result["processing_time_ms"],
    )
    return result
