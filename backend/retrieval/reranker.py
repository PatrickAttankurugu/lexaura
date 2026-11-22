"""Cross-encoder reranker: the second stage of LEXAURA's two-stage retrieval.

The bi-encoder retriever (all-MiniLM-L6-v2) cheaply fetches a pool of candidate
chunks. This module re-scores that pool with a cross-encoder
(ms-marco-MiniLM-L-6-v2), which jointly encodes the (query, chunk) pair and so
judges relevance far more accurately than separate embeddings can. Only the pool
is reranked, so the cost stays bounded regardless of corpus size.

The model-independent logic (score normalization, ordering, truncation) is split
into pure functions so it can be unit-tested without loading the transformer.
"""

from __future__ import annotations

import math
import threading

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("reranker")

_model = None  # lazily loaded CrossEncoder
_model_lock = threading.Lock()


def _sigmoid(x: float) -> float:
    """Map a cross-encoder logit to an interpretable 0-1 relevance probability."""
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    # Numerically stable form for large-magnitude negatives.
    ex = math.exp(x)
    return ex / (1.0 + ex)


def apply_rerank_scores(
    candidates: list[dict], raw_scores: list[float], top_k: int
) -> list[dict]:
    """Attach normalized cross-encoder scores, sort by them, and keep the top_k.

    Pure function: given candidates and their raw cross-encoder logits, returns a
    new list ordered best-first with a ``rerank_score`` (0-1) on each item. The
    original ``relevance_score`` (dense+keyword) is preserved for transparency.
    """
    if not candidates:
        return []

    scored = []
    for cand, raw in zip(candidates, raw_scores):
        item = dict(cand)
        item["rerank_score"] = round(_sigmoid(float(raw)), 4)
        scored.append(item)

    scored.sort(key=lambda c: c["rerank_score"], reverse=True)
    return scored[:top_k]


def _get_model():
    global _model
    with _model_lock:
        if _model is None:
            from sentence_transformers import CrossEncoder

            logger.info("loading_reranker_model", model=settings.reranker_model)
            _model = CrossEncoder(settings.reranker_model)
        return _model


def rerank(question: str, candidates: list[dict], top_k: int) -> list[dict]:
    """Rerank candidate chunks against the question with the cross-encoder.

    The caller decides whether reranking is on. If the model fails to load or
    score, the candidates come back truncated to top_k in their existing order
    and without a ``rerank_score``, which the retriever treats as "not reranked".
    """
    if not candidates:
        return []

    try:
        model = _get_model()
        pairs = [[question, c.get("text", "")] for c in candidates]
        raw_scores = model.predict(pairs)
        reranked = apply_rerank_scores(candidates, list(raw_scores), top_k)
        logger.info(
            "rerank_complete",
            candidates=len(candidates),
            returned=len(reranked),
        )
        return reranked
    except Exception as e:
        logger.error("rerank_failed_falling_back", error=str(e))
        return candidates[:top_k]
