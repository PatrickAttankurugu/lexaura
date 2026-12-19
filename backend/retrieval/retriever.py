"""Two-stage hybrid retrieval.

Stage 1 runs two independent retrievers over the whole corpus:

* dense: bi-encoder embeddings in Qdrant (semantic similarity)
* lexical: Okapi BM25 over the same chunks (exact terms, numbers, acronyms)

Their ranked lists are merged with Reciprocal Rank Fusion, which combines
*ranks* and so needs no score normalisation between a cosine similarity and an
unbounded BM25 score.

Stage 2 re-scores the fused shortlist with a cross-encoder. The cross-encoder
score is the one shown to the user and the one the abstention gate reads: when
even the best passage is judged irrelevant, the pipeline declines to answer.
"""

from __future__ import annotations

import asyncio
import math
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

from backend.config import settings
from backend.retrieval.bm25 import get_bm25_index, tokenize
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
VALID_MODES = frozenset({"hybrid", "dense", "bm25"})

# Embedded Qdrant is a single in-process store; serialise access to it.
_embedded_lock = threading.Lock()

# Regulatory synonym expansion: abbreviations and their full forms, so a query
# written one way still matches a passage written the other way. Applied to the
# lexical (BM25) query only; the dense retriever already handles paraphrase.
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


def contains_term(text_lower: str, term: str) -> bool:
    """Whole-word (or whole-phrase) match, tolerant of a plural "s".

    Substring matching is wrong for short acronyms: "nin" is inside "opening",
    "str" inside "restrictions", "fic" inside "specific".
    """
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}s?(?![a-z0-9])", text_lower) is not None


def expand_query(question: str) -> str:
    """Expand a query with regulatory synonyms for better lexical coverage.

    'KYC requirements' becomes
    'KYC requirements know your customer customer due diligence cdd ...'.
    """
    question_lower = question.lower()
    expansions: list[str] = []

    for term, synonyms in REGULATORY_SYNONYMS.items():
        if contains_term(question_lower, term):
            expansions.extend(synonyms)
        else:
            for syn in synonyms:
                if contains_term(question_lower, syn):
                    expansions.append(term)
                    expansions.extend(s for s in synonyms if s != syn)
                    break

    if expansions:
        return f"{question} {' '.join(expansions)}"
    return question


def rrf_fuse(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion over several ranked ID lists.

    score(d) = sum over lists of 1 / (k + rank(d)), rank starting at 1. A
    document missing from a list simply contributes nothing for that list.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
    return scores


def _deduplicate_sources(candidates: list[dict], top_k: int) -> list[dict]:
    """Cap chunks per document so one long document cannot fill the result."""
    seen_titles: dict[str, int] = {}
    seen_texts: set[str] = set()
    max_per_doc = max(2, math.ceil(top_k * 0.6))
    deduped = []
    for c in candidates:
        text_key = c.get("text", "")[:200]
        if text_key and text_key in seen_texts:
            continue
        title = c["source_title"]
        if seen_titles.get(title, 0) >= max_per_doc:
            continue
        seen_titles[title] = seen_titles.get(title, 0) + 1
        seen_texts.add(text_key)
        deduped.append(c)
        if len(deduped) >= top_k:
            break
    return deduped


def _candidate(payload: dict, point_id: str) -> dict:
    return {
        "id": point_id,
        "text": payload.get("text", ""),
        "source_title": payload.get("source_title", "Unknown"),
        "regulatory_body": payload.get("regulatory_body", "Unknown"),
        "country": payload.get("country", "Unknown"),
        "year": payload.get("year", 0),
        "category": payload.get("category", ""),
        "url": payload.get("url", ""),
        "provenance": payload.get("provenance", "official_document"),
        "page": payload.get("page"),
        "section": payload.get("section"),
        "dense_score": None,
        "dense_rank": None,
        "bm25_score": None,
        "bm25_rank": None,
        "rrf_score": 0.0,
        "rerank_score": None,
        "relevance_score": 0.0,
    }


@dataclass
class RetrievalResult:
    """Everything one retrieval pass produced."""

    sources: list[dict]
    abstain: bool = False
    top_score: float | None = None
    timings_ms: dict[str, int] = field(default_factory=dict)
    trace: dict | None = None


def _dense_search(
    question: str, country: str | None, limit: int, official_only: bool = False
) -> list[tuple[dict, str, float]]:
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    from backend.ingestion.embedder import embed_query
    from backend.retrieval.vector_store import get_qdrant_client

    must = [FieldCondition(key="country", match=MatchValue(value=country))] if country else []
    must_not = (
        [FieldCondition(key="provenance", match=MatchValue(value="synthetic_fallback"))] if official_only else []
    )
    query_filter = Filter(must=must or None, must_not=must_not or None) if (must or must_not) else None
    vector = embed_query(question)
    client = get_qdrant_client()

    def _query():
        return client.query_points(
            collection_name=settings.collection_name,
            query=vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        ).points

    if settings.qdrant_path:
        with _embedded_lock:
            points = _query()
    else:
        points = _query()
    return [(p.payload or {}, str(p.id), float(p.score)) for p in points]


class SearchIndex(Protocol):
    """The two first-stage searches retrieval needs. Fusion, reranking and the
    abstention gate are shared, so any index gets the same pipeline.

    The regulatory corpus is one implementation (:class:`CorpusIndex`); a
    visitor's uploaded documents are another (``backend.uploads.session``).
    """

    def dense_search(self, question: str, country: str | None, limit: int) -> list[tuple[dict, str, float]]:
        """(payload, id, cosine similarity) best first."""
        ...

    def lexical_search(self, query: str, country: str | None, limit: int) -> list[tuple[dict, float]]:
        """(payload with an ``id`` key, BM25 score) best first."""
        ...


class CorpusIndex:
    """The regulatory corpus: Qdrant for dense search, the in-process BM25 index for lexical.

    ``include_synthetic`` None follows ``settings.include_synthetic``; the
    evaluation passes True or False to measure the corpus both ways.
    """

    def __init__(self, include_synthetic: bool | None = None) -> None:
        self._include_synthetic = include_synthetic

    @property
    def official_only(self) -> bool:
        include = settings.include_synthetic if self._include_synthetic is None else self._include_synthetic
        return not include

    def dense_search(self, question: str, country: str | None, limit: int) -> list[tuple[dict, str, float]]:
        return _dense_search(question, country, limit, self.official_only)

    def lexical_search(self, query: str, country: str | None, limit: int) -> list[tuple[dict, float]]:
        return get_bm25_index().search(query, top_k=limit, country=country, official_only=self.official_only)


CORPUS_INDEX = CorpusIndex()


def retrieve_full(
    question: str,
    jurisdiction: str = "all",
    top_k: int = 5,
    *,
    mode: str | None = None,
    rerank: bool | None = None,
    with_trace: bool = False,
    index: SearchIndex | None = None,
) -> RetrievalResult:
    """Run the full retrieval pipeline (synchronous; call from a worker thread).

    ``mode`` and ``rerank`` override the configured defaults, which is how the
    evaluation harness runs its ablation. ``index`` defaults to the regulatory
    corpus; upload mode passes a session index.
    """
    index = index or CORPUS_INDEX
    mode = mode or settings.retrieval_mode
    if mode not in VALID_MODES:
        raise ValueError(f"Unknown retrieval mode: {mode}")
    use_rerank = settings.rerank_enabled if rerank is None else rerank
    country = JURISDICTION_MAP.get(jurisdiction.lower())
    fetch_k = max(settings.fetch_k, top_k * 4)
    timings: dict[str, int] = {}
    pool: dict[str, dict] = {}
    rankings: list[list[str]] = []
    expanded = expand_query(question)

    if mode in ("hybrid", "dense"):
        t0 = time.perf_counter()
        dense_ids: list[str] = []
        for rank, (payload, point_id, score) in enumerate(index.dense_search(question, country, fetch_k), start=1):
            cand = pool.setdefault(point_id, _candidate(payload, point_id))
            cand["dense_score"] = round(score, 4)
            cand["dense_rank"] = rank
            dense_ids.append(point_id)
        rankings.append(dense_ids)
        timings["dense_ms"] = int((time.perf_counter() - t0) * 1000)

    if mode in ("hybrid", "bm25"):
        t0 = time.perf_counter()
        bm25_ids: list[str] = []
        hits = index.lexical_search(expanded, country, fetch_k)
        for rank, (payload, score) in enumerate(hits, start=1):
            point_id = payload["id"]
            cand = pool.setdefault(point_id, _candidate(payload, point_id))
            cand["bm25_score"] = round(score, 3)
            cand["bm25_rank"] = rank
            bm25_ids.append(point_id)
        rankings.append(bm25_ids)
        timings["bm25_ms"] = int((time.perf_counter() - t0) * 1000)

    fused = rrf_fuse(rankings, k=settings.rrf_k)
    best_possible = len(rankings) / (settings.rrf_k + 1) if rankings else 1.0
    for point_id, score in fused.items():
        pool[point_id]["rrf_score"] = round(score, 5)
        pool[point_id]["relevance_score"] = round(score / best_possible, 4)
    candidates = sorted(pool.values(), key=lambda c: c["rrf_score"], reverse=True)

    abstain = False
    top_score: float | None = None
    if use_rerank and candidates:
        from backend.retrieval.reranker import rerank as cross_encoder_rerank

        t0 = time.perf_counter()
        shortlist = _deduplicate_sources(candidates, max(settings.rerank_pool, top_k))
        reranked = cross_encoder_rerank(question, shortlist, len(shortlist))
        timings["rerank_ms"] = int((time.perf_counter() - t0) * 1000)
        was_reranked = bool(reranked) and reranked[0].get("rerank_score") is not None
        if was_reranked:
            for cand in reranked:
                cand["relevance_score"] = cand["rerank_score"]
            top_score = reranked[0]["rerank_score"]
            abstain = settings.abstain_threshold > 0 and top_score < settings.abstain_threshold
        ordered = reranked
    else:
        ordered = candidates

    retrieved = _deduplicate_sources(ordered, top_k)

    logger.info(
        "retrieval_complete",
        mode=mode,
        rerank=use_rerank,
        jurisdiction=jurisdiction,
        candidates=len(candidates),
        returned=len(retrieved),
        top_score=top_score,
        abstain=abstain,
        **timings,
    )

    trace = None
    if with_trace:
        trace = _build_trace(question, expanded, mode, use_rerank, candidates, ordered, retrieved, timings, top_score, abstain)
    return RetrievalResult(
        sources=retrieved, abstain=abstain, top_score=top_score, timings_ms=timings, trace=trace
    )


def _build_trace(
    question: str,
    expanded: str,
    mode: str,
    use_rerank: bool,
    candidates: list[dict],
    ordered: list[dict],
    retrieved: list[dict],
    timings: dict[str, int],
    top_score: float | None,
    abstain: bool,
) -> dict:
    """Assemble a readable trace of the retrieval pipeline for the UI."""
    selected_ids = {c["id"] for c in retrieved}
    rerank_by_id = {c["id"]: c.get("rerank_score") for c in ordered}
    question_tokens = set(tokenize(question))
    expansion_terms = sorted(set(tokenize(expanded)) - question_tokens)

    # Show the final order first, then the best of what was fused but not kept.
    shown = list(ordered[:12])
    shown_ids = {c["id"] for c in shown}
    shown += [c for c in candidates if c["id"] not in shown_ids][: max(0, 14 - len(shown))]

    rows = [
        {
            "source_title": c["source_title"],
            "country": c["country"],
            "page": c.get("page"),
            "section": c.get("section"),
            "provenance": c.get("provenance", "official_document"),
            "dense_rank": c.get("dense_rank"),
            "dense_score": c.get("dense_score"),
            "bm25_rank": c.get("bm25_rank"),
            "bm25_score": c.get("bm25_score"),
            "rrf_score": c.get("rrf_score"),
            "rerank_score": rerank_by_id.get(c["id"]),
            "selected": c["id"] in selected_ids,
            "snippet": c["text"][:160],
        }
        for c in shown
    ]

    return {
        "original_query": question,
        "expanded_query": expanded,
        "expansion_terms": expansion_terms,
        "mode": mode,
        "rerank": use_rerank,
        "rrf_k": settings.rrf_k,
        "dense_candidates": sum(1 for c in candidates if c.get("dense_rank")),
        "bm25_candidates": sum(1 for c in candidates if c.get("bm25_rank")),
        "both_candidates": sum(1 for c in candidates if c.get("dense_rank") and c.get("bm25_rank")),
        "fused_count": len(candidates),
        "final_count": len(retrieved),
        "top_score": top_score,
        "abstain_threshold": settings.abstain_threshold,
        "abstained": abstain,
        "timings_ms": timings,
        "embedding_model": settings.embedding_model,
        "reranker_model": settings.reranker_model if use_rerank else None,
        "candidates": rows,
    }


def retrieve(question: str, jurisdiction: str = "all", top_k: int = 5) -> list[dict]:
    """Retrieve relevant chunks (synchronous, for scripts and the MCP server)."""
    return retrieve_full(question, jurisdiction, top_k).sources


async def aretrieve_full(
    question: str,
    jurisdiction: str = "all",
    top_k: int = 5,
    with_trace: bool = False,
    index: SearchIndex | None = None,
) -> RetrievalResult:
    """Async wrapper: runs retrieval in a worker thread so the event loop stays free."""
    return await asyncio.to_thread(
        retrieve_full, question, jurisdiction, top_k, with_trace=with_trace, index=index
    )
