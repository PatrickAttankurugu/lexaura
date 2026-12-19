"""Answer generation: prompt assembly, LLM calls, confidence and fallbacks.

The concrete LLM lives behind :mod:`backend.generation.llm_provider`. This
module builds the numbered-passage prompt, runs blocking LLM calls in worker
threads, and provides the two non-LLM answers the pipeline can fall back to:
an abstention (nothing relevant was retrieved) and an extractive answer (the
LLM is unavailable, so the best passages are quoted directly).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncGenerator

from backend.generation.llm_provider import LLMResult, classify_llm_error, get_provider
from backend.generation.prompts import (
    COMPARISON_PROMPT_TEMPLATE,
    SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE,
)
from backend.retrieval.bm25 import tokenize
from backend.retrieval.retriever import JURISDICTION_MAP, contains_term, expand_query
from backend.utils.logger import get_logger

logger = get_logger("generator")

CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "KYC": [
        "kyc", "know your customer", "customer due diligence", "cdd",
        "identification", "verification", "beneficial owner", "beneficial ownership",
        "pep", "politically exposed", "public official",
        "due diligence", "edd", "enhanced due diligence",
    ],
    "AML": [
        "aml", "anti-money laundering", "money laundering", "laundering",
        "ml/tf", "greylist", "grey list", "blacklist", "fatf",
        "compliance framework", "compliance failure",
    ],
    "Reporting": [
        "report", "reporting", "str", "sar", "ctr", "suspicious transaction",
        "filing", "nfiu", "fic", "threshold",
    ],
    "Sanctions": [
        "sanction", "ofac", "un sanctions", "designated person",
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

RISK_KEYWORDS: dict[str, list[str]] = {
    "critical": [
        "sanctions violation", "terrorism financing", "proliferation",
        "blacklist", "designated person", "asset freeze",
    ],
    "high": [
        "pep", "politically exposed", "money laundering",
        "suspicious transaction", "str filing", "non-compliance",
        "penalties", "enforcement", "greylist", "grey list",
        "beneficial ownership", "shell company",
    ],
    "medium": [
        "kyc", "due diligence", "transaction monitoring",
        "reporting threshold", "ctr", "risk assessment",
        "correspondent banking", "wire transfer",
    ],
    "low": [
        "general compliance", "regulatory overview", "definition",
        "mobile money tier", "account opening",
    ],
}

FOLLOW_UPS: dict[str, list[str]] = {
    "KYC": [
        "What documents are required for enhanced due diligence?",
        "How do KYC requirements differ for corporate and individual accounts?",
        "What are the KYC requirements for non-resident account holders?",
        "How often must KYC records be updated?",
    ],
    "AML": [
        "What are the penalties for AML non-compliance?",
        "How does the FATF greylist affect correspondent banking?",
        "What internal controls are required for AML compliance?",
        "Which African countries are currently on the FATF greylist?",
    ],
    "Reporting": [
        "What is the timeline for filing suspicious transaction reports?",
        "What triggers a currency transaction report?",
        "What are the consequences of late STR filing?",
        "How do reporting requirements differ across African jurisdictions?",
    ],
    "Sanctions": [
        "How frequently must sanctions lists be screened?",
        "What are the obligations for frozen asset reporting?",
        "How do UN sanctions apply in African jurisdictions?",
        "What is the process for de-listing from sanctions?",
    ],
    "Penalties": [
        "What are the largest AML fines issued in Africa?",
        "Can individual officers face personal liability?",
        "What triggers licence revocation for compliance failures?",
        "How do enforcement trends differ across jurisdictions?",
    ],
    "Digital Identity": [
        "What biometric verification requirements exist for mobile money?",
        "How do e-KYC regulations differ across African countries?",
        "What are the KYC tiers for mobile money operators?",
        "How is virtual asset regulation evolving in Africa?",
    ],
}

DEFAULT_FOLLOW_UPS = [
    "What are the compliance implications for financial institutions?",
    "How do requirements differ between Nigeria and Ghana?",
    "What penalties apply for non-compliance?",
    "What are the customer due diligence requirements in this area?",
]


def classify_query(question: str) -> str:
    """Keyword topic label for a question (whole-word matching)."""
    question_lower = question.lower()
    best_category = "General"
    best_score = 0
    for category, keywords in CATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if contains_term(question_lower, kw))
        if score > best_score:
            best_score = score
            best_category = category
    return best_category


def classify_risk(question: str) -> str:
    """Keyword risk label for a question: critical, high, medium or low."""
    question_lower = question.lower()
    for level in ["critical", "high", "medium", "low"]:
        for kw in RISK_KEYWORDS[level]:
            if contains_term(question_lower, kw):
                return level
    return "medium"


def compute_confidence(
    question: str,
    sources: list[dict],
    answer: str,
    jurisdiction: str,
    groundedness: float | None = None,
) -> dict:
    """Blend retrieval strength, groundedness and jurisdiction match into one score.

    ``source_coverage`` is the mean relevance of the three best passages, where
    relevance is the cross-encoder score that ordered them. Groundedness, when
    the grounding pass has run, carries the most weight because it is the only
    term that looks at what the answer actually says.
    """
    top_scores = sorted((s.get("relevance_score", 0) or 0 for s in sources), reverse=True)[:3]
    source_coverage = min(1.0, sum(top_scores) / len(top_scores)) if top_scores else 0.0

    markers = len(re.findall(r"\[\d{1,2}(?:\s*,\s*\d{1,2})*\]", answer))
    citation_density = min(1.0, markers / 8)

    target_country = JURISDICTION_MAP.get(jurisdiction)
    if target_country is None:
        jurisdiction_match = 1.0
    else:
        matching = sum(1 for s in sources if s.get("country") == target_country)
        jurisdiction_match = matching / max(len(sources), 1)

    if groundedness is not None:
        overall = source_coverage * 0.35 + groundedness * 0.45 + jurisdiction_match * 0.2
    else:
        overall = source_coverage * 0.45 + citation_density * 0.3 + jurisdiction_match * 0.25

    if overall >= 0.7:
        level = "high"
    elif overall >= 0.4:
        level = "medium"
    else:
        level = "low"

    breakdown = {
        "source_coverage": round(source_coverage, 2),
        "citation_density": round(citation_density, 2),
        "jurisdiction_match": round(jurisdiction_match, 2),
        "overall": round(overall, 2),
        "level": level,
    }
    if groundedness is not None:
        breakdown["groundedness"] = round(groundedness, 2)
    return breakdown


def _is_similar(q1: str, q2: str) -> bool:
    words1 = set(q1.split())
    words2 = set(q2.split())
    if not words1 or not words2:
        return False
    return len(words1 & words2) / min(len(words1), len(words2)) > 0.6


def generate_follow_ups(question: str, category: str) -> list[str]:
    """Up to three canned follow-up questions for the question's topic."""
    suggestions = FOLLOW_UPS.get(category, DEFAULT_FOLLOW_UPS)
    question_lower = question.lower()
    return [s for s in suggestions if not _is_similar(question_lower, s.lower())][:3]


def _locator(src: dict) -> str:
    """Human-readable position of a passage inside its document."""
    parts = []
    if src.get("section"):
        parts.append(str(src["section"]))
    if src.get("page"):
        parts.append(f"p. {src['page']}")
    return ", ".join(parts)


def build_context(sources: list[dict], start: int = 1) -> str:
    """Render passages as a numbered list the model can cite as [n]."""
    parts = []
    for i, src in enumerate(sources, start):
        header = f"[{i}] {src['source_title']} ({src['country']}, {src['year']})"
        locator = _locator(src)
        if locator:
            header += f" | {locator}"
        if src.get("provenance") == "synthetic_fallback":
            header += " | synthetic summary, not official text"
        parts.append(f"{header}\n{src['text']}")
    return "\n\n".join(parts)


def build_prompt(question: str, sources: list[dict], jurisdiction: str) -> str:
    """The user prompt for a single question."""
    return USER_PROMPT_TEMPLATE.format(
        question=question, jurisdiction=jurisdiction, context=build_context(sources)
    )


async def generate_answer(
    question: str, sources: list[dict], jurisdiction: str = "all", system_prompt: str | None = None
) -> LLMResult:
    """Generate a complete answer. Raises LLMError on failure."""
    prompt = build_prompt(question, sources, jurisdiction)
    return await asyncio.to_thread(get_provider().generate_result, system_prompt or SYSTEM_PROMPT, prompt)


async def generate_answer_stream(
    question: str,
    sources: list[dict],
    jurisdiction: str = "all",
    usage: dict | None = None,
    system_prompt: str | None = None,
) -> AsyncGenerator[str, None]:
    """Stream an answer chunk by chunk. Raises LLMError on failure.

    The provider is synchronous, so it runs in a worker thread that feeds an
    asyncio queue. An exception in the worker is put on the queue and re-raised
    here; without that the stream would end as if the answer were complete.
    """
    provider = get_provider()
    prompt = build_prompt(question, sources, jurisdiction)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str | Exception | None] = asyncio.Queue()

    def _worker() -> None:
        try:
            for chunk in provider.generate_stream(system_prompt or SYSTEM_PROMPT, prompt, usage):
                loop.call_soon_threadsafe(queue.put_nowait, chunk)
        except Exception as e:  # noqa: BLE001 - forwarded to the consumer below
            loop.call_soon_threadsafe(queue.put_nowait, classify_llm_error(e))
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    loop.run_in_executor(None, _worker)

    while True:
        item = await queue.get()
        if item is None:
            break
        if isinstance(item, Exception):
            raise item
        yield item


async def generate_comparison(topic: str, jurisdiction_sources: dict[str, list[dict]]) -> LLMResult:
    """Generate a cross-jurisdiction comparison.

    Passages are numbered across the whole list, in the order of
    ``jurisdiction_sources``, so ``[n]`` indexes the flattened source list.
    """
    blocks = []
    number = 1
    for jurisdiction, sources in jurisdiction_sources.items():
        label = JURISDICTION_MAP.get(jurisdiction) or jurisdiction
        body = build_context(sources, start=number) if sources else "(no passages found)"
        blocks.append(f"=== {label} ===\n{body}")
        number += len(sources)

    prompt = COMPARISON_PROMPT_TEMPLATE.format(
        topic=topic,
        jurisdictions=", ".join(JURISDICTION_MAP.get(j) or j for j in jurisdiction_sources),
        context="\n\n".join(blocks),
    )
    return await asyncio.to_thread(get_provider().generate_result, SYSTEM_PROMPT, prompt)


# --- Non-LLM answers -------------------------------------------------------

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z(])")


def _best_sentences(question_tokens: set[str], text: str, limit: int = 2) -> list[str]:
    """The sentences of a passage that share the most terms with the question."""
    scored = []
    for position, sentence in enumerate(_SENTENCE_SPLIT_RE.split(text)):
        sentence = " ".join(sentence.split())
        tokens = tokenize(sentence)
        # Skip fragments, and glossary or table lines (few real words per character).
        if len(sentence) < 60 or len(tokens) < 8:
            continue
        overlap = len(question_tokens & set(tokens))
        if overlap < 2:
            continue
        # Overlap density, so a long sentence does not win on length alone.
        scored.append((overlap / (len(tokens) ** 0.5), -position, sentence))
    scored.sort(reverse=True)
    chosen = sorted(scored[:limit], key=lambda item: -item[1])
    return [s[:420] for _, _, s in chosen]


def build_extractive_answer(question: str, sources: list[dict], reason: str) -> str:
    """Answer without the LLM by quoting the best-matching source sentences.

    Used when the model is rate limited, timed out or not configured. The text
    says so plainly: this is retrieval output, not a written answer.
    """
    question_tokens = set(tokenize(expand_query(question)))
    lines = [
        "**Direct Answer**",
        f"The language model is not available right now ({reason}), so this is an extractive "
        "answer: the most relevant passages found for your question, quoted directly from the "
        "sources and not summarised.",
        "",
        "**Relevant Passages**",
    ]
    for number, src in enumerate(sources[:4], start=1):
        for sentence in _best_sentences(question_tokens, src.get("text", "")):
            lines.append(f"- {sentence} [{number}]")
    lines += ["", "**Key References**"]
    for number, src in enumerate(sources[:4], start=1):
        lines.append(f"- [{number}] {src['source_title']} ({src['country']}, {src['year']})")
    return "\n".join(lines)


def build_abstention_answer(top_score: float | None, threshold: float, scope: str = "corpus") -> str:
    """The answer given when retrieval found nothing relevant enough to use."""
    detail = ""
    if top_score is not None:
        detail = (
            f" The closest passage scored {top_score:.3f} for relevance, below the "
            f"{threshold:.2f} needed to answer."
        )
    if scope == "upload":
        return (
            "**Direct Answer**\n"
            "LEXAURA did not find passages in your uploaded documents that address this question, so "
            "it is not answering." + detail + "\n\n"
            "Try rephrasing the question with terms the documents use, or upload the document that "
            "covers it."
        )
    return (
        "**Direct Answer**\n"
        "LEXAURA did not find passages in its corpus that address this question, so it is not "
        "answering." + detail + "\n\n"
        "The corpus covers anti-money laundering, counter-terrorist financing, customer due "
        "diligence, reporting and sanctions rules for Nigeria, Ghana, Kenya and South Africa, "
        "and the FATF standards. Try rephrasing the question, or widen the jurisdiction filter."
    )
