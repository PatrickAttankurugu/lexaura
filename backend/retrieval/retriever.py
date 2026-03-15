"""Hybrid search retriever combining dense vector search with keyword re-ranking."""

import asyncio
import math
import re
from collections import Counter
from functools import partial

from qdrant_client.models import Filter, FieldCondition, MatchValue

from backend.config import settings
from backend.ingestion.embedder import embed_query
from backend.retrieval.vector_store import get_qdrant_client
from backend.utils.logger import get_logger

logger = get_logger("retriever")

JURISDICTION_MAP: dict[str, str | None] = {
    "nigeria": "Nigeria",
    "ghana": "Ghana",
    "kenya": "Kenya",
    "south_africa": "South Africa",
    "international": "International",
    "all": None,
}

VALID_JURISDICTIONS = frozenset(JURISDICTION_MAP.keys())

# Regulatory synonym expansion — maps abbreviations and common terms to their
# full forms so that queries match chunks using different terminology.
REGULATORY_SYNONYMS: dict[str, list[str]] = {
    "kyc": ["know your customer", "customer due diligence", "cdd", "customer identification", "cip"],
    "aml": ["anti-money laundering", "money laundering prevention", "ml/tf"],
    "cft": ["countering the financing of terrorism", "counter terrorism financing", "combating financing of terrorism"],
    "str": ["suspicious transaction report", "suspicious activity report", "sar"],
    "ctr": ["currency transaction report", "cash transaction report"],
    "pep": ["politically exposed person", "politically exposed persons", "public official", "senior political figure"],
    "edd": ["enhanced due diligence", "advanced due diligence", "heightened due diligence"],
    "bvn": ["bank verification number"],
    "nin": ["national identification number"],
    "fatf": ["financial action task force"],
    "nfiu": ["nigeria financial intelligence unit"],
    "fic": ["financial intelligence centre", "financial intelligence center"],
    "fica": ["financial intelligence centre act"],
    "cbn": ["central bank of nigeria"],
    "bog": ["bank of ghana"],
    "cbk": ["central bank of kenya"],
    "sarb": ["south african reserve bank"],
    "greylist": ["grey list", "gray list", "graylist", "increased monitoring"],
    "beneficial owner": ["beneficial ownership", "ultimate beneficial owner", "ubo"],
    "sanctions": ["targeted financial sanctions", "designated persons", "sanctions screening"],
    "de-risking": ["derisking", "de risking", "correspondent banking withdrawal"],
    "goaml": ["go aml", "goaml portal", "aml reporting portal"],
    "tipping off": ["tipping-off", "tip off", "alerting suspect"],
    "travel rule": ["wire transfer rule", "originator information"],
    "mobile money": ["mobile financial services", "mfs", "e-money", "electronic money"],
}

# Common regulatory stop words to ignore in keyword scoring
_STOP_WORDS = frozenset(
    "the a an is are was were be been being have has had do does did will would "
    "shall should may might can could of in to for on with at by from as into "
    "through during before after above below between and or but not no nor so "
    "yet both either neither each every all any few more most other some such "
    "what which who whom this that these those it its".split()
)


def _tokenize(text: str) -> list[str]:
    """Simple whitespace + punctuation tokenizer, lowercased, stop words removed."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if w not in _STOP_WORDS and len(w) > 1]


def expand_query(question: str) -> str:
    """Expand a query with regulatory synonyms for better retrieval coverage.

    For example, 'KYC requirements' becomes
    'KYC know your customer customer due diligence cdd requirements'.
    """
    question_lower = question.lower()
    expansions: list[str] = []

    for term, synonyms in REGULATORY_SYNONYMS.items():
        if term in question_lower:
            expansions.extend(synonyms)
        else:
            for syn in synonyms:
                if syn in question_lower:
                    expansions.append(term)
                    expansions.extend(s for s in synonyms if s != syn)
                    break

    if expansions:
        return f"{question} {' '.join(expansions)}"
    return question


def _keyword_score(query_tokens: list[str], text: str) -> float:
    """Compute a simple BM25-inspired keyword relevance score."""
    doc_tokens = _tokenize(text)
    if not doc_tokens or not query_tokens:
        return 0.0

    doc_freq = Counter(doc_tokens)
    doc_len = len(doc_tokens)
    avg_dl = 500  # approximate average chunk length in tokens
    k1 = 1.5
    b = 0.75

    score = 0.0
    for qt in query_tokens:
        tf = doc_freq.get(qt, 0)
        if tf == 0:
            continue
        numerator = tf * (k1 + 1)
        denominator = tf + k1 * (1 - b + b * doc_len / avg_dl)
        score += numerator / denominator

    return score / len(query_tokens) if query_tokens else 0.0


def _deduplicate_sources(candidates: list[dict], top_k: int) -> list[dict]:
    """Remove near-duplicate chunks from the same document."""
    seen_titles: dict[str, int] = {}
    max_per_doc = max(2, math.ceil(top_k * 0.6))
    deduped = []
    for c in candidates:
        title = c["source_title"]
        seen_titles[title] = seen_titles.get(title, 0) + 1
        if seen_titles[title] <= max_per_doc:
            deduped.append(c)
        if len(deduped) >= top_k:
            break
    return deduped


def _retrieve_sync(question: str, jurisdiction: str, top_k: int) -> list[dict]:
    """Synchronous retrieval logic (run in thread pool)."""
    client = get_qdrant_client()
    expanded = expand_query(question)
    query_vector = embed_query(question)
    query_tokens = _tokenize(expanded)

    search_filter = None
    country_value = JURISDICTION_MAP.get(jurisdiction.lower())
    if country_value:
        search_filter = Filter(
            must=[FieldCondition(key="country", match=MatchValue(value=country_value))]
        )

    fetch_k = min(top_k * 4, 40)
    results = client.search(
        collection_name=settings.collection_name,
        query_vector=query_vector,
        query_filter=search_filter,
        limit=fetch_k,
        with_payload=True,
    )

    VECTOR_WEIGHT = 0.7
    KEYWORD_WEIGHT = 0.3

    candidates = []
    for point in results:
        payload = point.payload or {}
        text = payload.get("text", "")
        kw_score = _keyword_score(query_tokens, text)
        combined = VECTOR_WEIGHT * point.score + KEYWORD_WEIGHT * kw_score

        candidates.append(
            {
                "text": text,
                "source_title": payload.get("source_title", "Unknown"),
                "regulatory_body": payload.get("regulatory_body", "Unknown"),
                "country": payload.get("country", "Unknown"),
                "year": payload.get("year", 0),
                "category": payload.get("category", ""),
                "url": payload.get("url", ""),
                "relevance_score": round(combined, 4),
            }
        )

    candidates.sort(key=lambda c: c["relevance_score"], reverse=True)
    retrieved = _deduplicate_sources(candidates, top_k)

    logger.info(
        "retrieval_complete",
        question_length=len(question),
        jurisdiction=jurisdiction,
        candidates_fetched=len(results),
        results_returned=len(retrieved),
    )
    return retrieved


def retrieve(question: str, jurisdiction: str = "all", top_k: int = 5) -> list[dict]:
    """Retrieve relevant regulatory chunks (synchronous, for MCP/scripts)."""
    return _retrieve_sync(question, jurisdiction, top_k)


async def aretrieve(question: str, jurisdiction: str = "all", top_k: int = 5) -> list[dict]:
    """Retrieve relevant regulatory chunks (async, non-blocking for FastAPI)."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, partial(_retrieve_sync, question, jurisdiction, top_k)
    )
