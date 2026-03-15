"""Gemini API call with streaming support, confidence scoring, and follow-up suggestions."""

import asyncio
import re
from collections.abc import AsyncGenerator
from functools import partial

from google import genai
from google.genai import types

from backend.config import settings
from backend.generation.prompts import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE, COMPARISON_PROMPT_TEMPLATE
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

# Risk classification keywords — maps query topics to risk levels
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


def classify_risk(question: str) -> str:
    """Classify the risk level of a regulatory query."""
    question_lower = question.lower()
    for level in ["critical", "high", "medium", "low"]:
        for kw in RISK_KEYWORDS[level]:
            if kw in question_lower:
                return level
    return "medium"


def compute_confidence(
    question: str,
    sources: list[dict],
    answer: str,
    jurisdiction: str,
) -> dict:
    """Compute a confidence breakdown for the generated answer."""
    # Source coverage: how many sources have reasonable relevance
    scores = [s.get("relevance_score", 0) for s in sources]
    avg_score = sum(scores) / len(scores) if scores else 0
    high_relevance_count = sum(1 for s in scores if s > 0.5)
    source_coverage = min(1.0, (high_relevance_count / max(len(sources), 1)) * 1.2)

    # Citation density: count regulatory citations in the answer
    citation_patterns = [
        r"Section\s+\d",
        r"Act\s+\d{3,4}",
        r"Regulation[s]?\s+\d",
        r"Part\s+[IVX]+",
        r"(?:NGN|GHS|KES|ZAR|USD)\s+[\d,.]+",
        r"\d{4}\s+(?:Act|Regulation|Directive|Guideline)",
        r"R\.\d+",
    ]
    citation_count = sum(
        len(re.findall(pat, answer, re.IGNORECASE)) for pat in citation_patterns
    )
    citation_density = min(1.0, citation_count / 8)

    # Jurisdiction match
    if jurisdiction == "all":
        jurisdiction_match = 1.0
    else:
        from backend.retrieval.retriever import JURISDICTION_MAP
        target_country = JURISDICTION_MAP.get(jurisdiction)
        matching = sum(1 for s in sources if s.get("country") == target_country)
        jurisdiction_match = matching / max(len(sources), 1)

    overall = (source_coverage * 0.35 + citation_density * 0.35 + jurisdiction_match * 0.3)

    if overall >= 0.7:
        level = "high"
    elif overall >= 0.4:
        level = "medium"
    else:
        level = "low"

    return {
        "source_coverage": round(source_coverage, 2),
        "citation_density": round(citation_density, 2),
        "jurisdiction_match": round(jurisdiction_match, 2),
        "overall": round(overall, 2),
        "level": level,
    }


def generate_follow_ups(question: str, category: str) -> list[str]:
    """Generate contextual follow-up question suggestions based on the query."""
    follow_ups_by_category: dict[str, list[str]] = {
        "KYC": [
            "What documents are required for enhanced due diligence?",
            "How do KYC requirements differ for corporate vs individual accounts?",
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
            "What triggers license revocation for compliance failures?",
            "How do enforcement trends differ across jurisdictions?",
        ],
        "Digital Identity": [
            "What biometric verification requirements exist for mobile money?",
            "How do e-KYC regulations differ across African countries?",
            "What are the KYC tiers for mobile money operators?",
            "How is virtual asset regulation evolving in Africa?",
        ],
    }

    suggestions = follow_ups_by_category.get(category, [
        "What are the compliance implications for financial institutions?",
        "How do requirements differ between Nigeria and Ghana?",
        "What penalties apply for non-compliance?",
        "What are the latest regulatory updates in this area?",
    ])

    # Filter out suggestions too similar to the original question
    question_lower = question.lower()
    filtered = [s for s in suggestions if not _is_similar(question_lower, s.lower())]
    return filtered[:3]


def _is_similar(q1: str, q2: str) -> bool:
    """Check if two questions are substantially similar."""
    words1 = set(q1.split())
    words2 = set(q2.split())
    if not words1 or not words2:
        return False
    overlap = len(words1 & words2) / min(len(words1), len(words2))
    return overlap > 0.6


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


async def generate_comparison(
    topic: str,
    jurisdiction_sources: dict[str, list[dict]],
) -> str:
    """Generate a multi-jurisdiction comparison using Gemini."""
    context_parts = []
    for jurisdiction, sources in jurisdiction_sources.items():
        ctx = build_context(sources)
        context_parts.append(f"=== {jurisdiction.upper()} ===\n{ctx}")

    combined_context = "\n\n".join(context_parts)
    jurisdictions_list = ", ".join(jurisdiction_sources.keys())

    prompt = COMPARISON_PROMPT_TEMPLATE.format(
        topic=topic,
        jurisdictions=jurisdictions_list,
        context=combined_context,
    )

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, partial(_generate_sync, prompt))
