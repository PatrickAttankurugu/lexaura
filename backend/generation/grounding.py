"""Grounding / faithfulness verification — LEXAURA's signature trust layer.

The problem this solves: a RAG answer can *look* authoritative ("Section 3.2(a)
sets the threshold at NGN 5,000,000") while citing a regulation the retrieved
context never actually supports. For compliance work that confident hallucination
is the single most dangerous failure mode.

After the answer is generated, this module decomposes it into claims and checks
each claim against the *retrieved source text* — not the model's parametric
memory. Each claim is marked Verified or Unverified and tied to the specific
supporting passage, and the whole answer gets a real groundedness score that
replaces the old heuristic (which merely counted citation-shaped patterns).

Design: the embedding-dependent orchestration (`verify_grounding`) is kept thin;
all scoring math lives in pure functions (`build_claim_verdicts`,
`aggregate_grounding`, `_cosine`, `_lexical_overlap`, `_claim_weight`) so it is
unit-tested with synthetic vectors and no model load.
"""

from __future__ import annotations

import math
import re

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("grounding")

# Lines that are pure structure, not factual claims.
_HEADER_RE = re.compile(r"^\s*\**\s*(Direct Answer|Regulatory Requirements|Compliance Implications|Key References|Overview|Comparison by Jurisdiction|Key Differences|Harmonization with FATF|Practical Recommendation)\s*\**\s*:?\s*$", re.IGNORECASE)

# Markers of a high-stakes claim (specific citation / threshold / timeframe) that
# should weigh more heavily when scoring groundedness.
_CITATION_RE = re.compile(
    r"(Section\s+\d|Act\s+\d{3,4}|Regulation[s]?\s+\d|Part\s+[IVX]+|R\.\d+|"
    r"(?:NGN|GHS|KES|ZAR|USD)\s*[\d,.]+|\d{4}\s+(?:Act|Regulation|Directive|Guideline)|"
    r"\b\d+\s+(?:days?|hours?|months?)\b)",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "the a an is are was were be to of in for on with at by from as and or but not "
    "this that these those it its their there which who whom shall must may will".split()
)


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if w not in _STOP and len(w) > 1}


def _lexical_overlap(a: str, b: str) -> float:
    """Jaccard-style overlap of content words (0-1)."""
    wa, wb = _content_words(a), _content_words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _claim_weight(claim: str) -> float:
    """Claims with concrete citations/thresholds are riskier, so weigh them more."""
    return 4.0 if _CITATION_RE.search(claim) else 1.0


def _split_sentences(text: str) -> list[str]:
    # Strip bullet/markdown lead-ins, then split on sentence boundaries.
    cleaned = re.sub(r"^[\s\-\*•\d.]+", "", text.strip())
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z(])", cleaned)
    return [p.strip() for p in parts if p.strip()]


def extract_claims(answer: str) -> list[str]:
    """Decompose an answer into substantive, groundable claims.

    Drops markdown section headers and trivial fragments (e.g. "Yes."). A claim
    must carry enough lexical content to be worth verifying.
    """
    claims: list[str] = []
    for raw_line in answer.splitlines():
        line = raw_line.strip()
        if not line or _HEADER_RE.match(line):
            continue
        # Strip markdown emphasis/bullets for cleaner claim text.
        line = re.sub(r"\*\*|__", "", line)
        for sentence in _split_sentences(line):
            words = _WORD_RE.findall(sentence)
            if len(words) < 4:
                continue
            claims.append(sentence)
    return claims


def build_claim_verdicts(
    claims: list[str],
    units: list[dict],
    claim_vecs: list[list[float]],
    unit_vecs: list[list[float]],
    threshold: float,
) -> list[dict]:
    """Match each claim to its best-supporting source unit (pure function).

    ``units`` are source passages, each ``{"text", "source_index", "source_title"}``.
    Vectors are pre-computed and index-aligned to ``claims`` / ``units``. A claim
    is verified when its best combined score (cosine + light lexical overlap) meets
    ``threshold``. Returns one verdict dict per claim.
    """
    verdicts: list[dict] = []
    for claim, cvec in zip(claims, claim_vecs):
        best_score = -1.0
        best_unit: dict | None = None
        for unit, uvec in zip(units, unit_vecs):
            combined = 0.8 * _cosine(cvec, uvec) + 0.2 * _lexical_overlap(claim, unit["text"])
            if combined > best_score:
                best_score = combined
                best_unit = unit
        verified = best_score >= threshold and best_unit is not None
        verdicts.append(
            {
                "claim": claim,
                "verified": bool(verified),
                "similarity": round(max(best_score, 0.0), 4),
                "weight": _claim_weight(claim),
                "source_index": best_unit["source_index"] if verified and best_unit else None,
                "source_title": best_unit["source_title"] if verified and best_unit else None,
                "supporting_span": best_unit["text"] if verified and best_unit else None,
            }
        )
    return verdicts


def aggregate_grounding(verdicts: list[dict]) -> dict:
    """Roll per-claim verdicts into an overall groundedness score (pure function)."""
    if not verdicts:
        return {
            "score": 0.0,
            "level": "low",
            "verified_claims": 0,
            "total_claims": 0,
            "claims": [],
        }

    total_weight = sum(v["weight"] for v in verdicts)
    supported_weight = sum(v["weight"] for v in verdicts if v["verified"])
    score = round(supported_weight / total_weight, 3) if total_weight else 0.0

    if score >= 0.75:
        level = "high"
    elif score >= 0.4:
        level = "medium"
    else:
        level = "low"

    return {
        "score": score,
        "level": level,
        "verified_claims": sum(1 for v in verdicts if v["verified"]),
        "total_claims": len(verdicts),
        "claims": verdicts,
    }


def _source_units(sources: list[dict]) -> list[dict]:
    """Break each source chunk into sentence-level units for span-precise matching."""
    units: list[dict] = []
    for idx, src in enumerate(sources):
        title = src.get("source_title", "Unknown")
        for sentence in _split_sentences(src.get("text", "")):
            if len(_WORD_RE.findall(sentence)) >= 4:
                units.append({"text": sentence, "source_index": idx, "source_title": title})
    return units


def verify_grounding(answer: str, sources: list[dict], threshold: float | None = None) -> dict:
    """Verify an answer's claims against retrieved sources and score groundedness.

    Embeds claims and source sentence-units with the shared bi-encoder, delegates
    matching/scoring to the pure core, and returns the aggregate result. Degrades
    gracefully to an empty (low) result if there is nothing to verify or embedding
    fails — grounding must never break the answer path.
    """
    if threshold is None:
        threshold = settings.grounding_threshold

    claims = extract_claims(answer)
    units = _source_units(sources)
    if not claims or not units:
        return aggregate_grounding([])

    try:
        from backend.ingestion.embedder import embed_texts

        claim_vecs = embed_texts(claims)
        unit_vecs = embed_texts([u["text"] for u in units])
    except Exception as e:
        logger.error("grounding_embedding_failed", error=str(e))
        return aggregate_grounding([])

    verdicts = build_claim_verdicts(claims, units, claim_vecs, unit_vecs, threshold)
    result = aggregate_grounding(verdicts)
    logger.info(
        "grounding_complete",
        total_claims=result["total_claims"],
        verified_claims=result["verified_claims"],
        score=result["score"],
        level=result["level"],
    )
    return result
