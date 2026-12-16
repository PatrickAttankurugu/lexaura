"""Grounding and faithfulness verification.

A RAG answer can look authoritative while saying something its sources do not.
For compliance work that is the dangerous failure. After an answer is generated
this module splits it into claims and checks each one against the *retrieved
passages*, never against the model's memory.

Two independent checks decide a claim's status:

1. **Semantic support.** The claim is embedded and compared with every sentence
   (and adjacent sentence pair) of every retrieved passage. It is supported when
   the best match clears a similarity threshold.
2. **Figure check.** Embedding similarity cannot tell "NGN 5,000,000" from
   "NGN 10,000,000": the two sentences are near-identical vectors. So every
   amount, time limit, percentage and section number in the claim must literally
   appear in the retrieved passages. This check is deterministic.

A claim is ``supported`` when both pass, ``partial`` when the wording is
supported but a figure is not found, and ``unsupported`` otherwise.

When the claim carries inline citations, a third result is recorded: whether a
passage it *cites* is one that supports it (citation precision).

Known limit: semantic support is similarity, not entailment. A claim that
negates a source sentence can still score as similar. The figure check closes
the highest-stakes part of that gap; a natural-language-inference model would
close more at the cost of a third model in memory.

All scoring is in pure functions over pre-computed vectors, so it is unit
tested without loading any model.
"""

from __future__ import annotations

import math
import re

from backend.config import settings
from backend.generation.citations import extract_citations, strip_citations
from backend.utils.logger import get_logger

logger = get_logger("grounding")

# Lines that are structure, not claims.
_HEADER_RE = re.compile(
    r"^\s*\**\s*(Direct Answer|Regulatory Requirements|Compliance Implications|Key References|"
    r"Overview|Comparison by Jurisdiction|Key Differences|Harmonization with FATF|"
    r"Practical Recommendation|Relevant Passages|Details)\s*\**\s*:?\s*$",
    re.IGNORECASE,
)
_REFERENCES_HEADER_RE = re.compile(r"^\s*\**\s*Key References\s*\**\s*:?\s*$", re.IGNORECASE)

# Sentences where the model says the passages do not cover something. These are
# honest abstentions, not factual claims, and must not be scored as unsupported.
_ABSTENTION_RE = re.compile(
    r"(passages?|context|sources?|excerpts?) (provided |supplied |above )?(do|does|did) not\b"
    r"|\bnot (addressed|covered|stated|specified|provided|mentioned|included|found) in the "
    r"(passages?|context|sources?|excerpts?)"
    r"|\bno (information|passage|detail)s?\b.*\b(passages?|context|sources?)"
    r"|\bshould be (confirmed|verified|checked)\b"
    r"|\b(is|are) missing from the (passages?|context|sources?)",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "the a an is are was were be to of in for on with at by from as and or but not "
    "this that these those it its their there which who whom shall must may will".split()
)

_SCALE = {"thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000, "trillion": 1_000_000_000_000}
_UNIT_WORDS = (
    r"(?:business |working |calendar )?(?:days?|hours?|months?|years?|weeks?)|percent|per cent|%"
)
_CURRENCY = r"(?:NGN|GHS|KES|ZAR|USD|TZS|UGX|EUR|GBP|KSh|GH₵|₦|\$|€|£)"
# A number, with what surrounds it: optional currency before, optional scale or unit after.
_FIGURE_RE = re.compile(
    rf"(?P<currency>{_CURRENCY}\s?)?(?P<number>\d[\d,]*(?:\.\d+)?)"
    rf"(?:\s?(?P<scale>thousand|million|billion|trillion)\b)?"
    rf"(?:\s?(?P<unit>{_UNIT_WORDS}))?",
    re.IGNORECASE,
)
_SECTION_REF_RE = re.compile(
    r"\b(?:section|regulation|recommendation|article|part|schedule|paragraph|rule|act)\s+(\d{1,4})\b",
    re.IGNORECASE,
)
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15,
    "twenty": 20, "twenty-one": 21, "twenty-four": 24, "thirty": 30, "forty": 40,
    "forty-eight": 48, "fifty": 50, "sixty": 60, "seventy-two": 72, "ninety": 90,
    "hundred": 100,
}
_NUMBER_WORD_RE = re.compile(
    r"\b(" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")\b", re.IGNORECASE
)

# Outcome weights for the groundedness score.
_STATUS_CREDIT = {"supported": 1.0, "partial": 0.5, "unsupported": 0.0}


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if w not in _STOP and len(w) > 1}


def _lexical_overlap(a: str, b: str) -> float:
    """Jaccard overlap of content words (0-1)."""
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


def _canonical(number: str, scale: str | None = None) -> str:
    """'5,000,000' and '5 million' both become '5000000'."""
    value = float(number.replace(",", ""))
    if scale:
        value *= _SCALE[scale.lower()]
    return str(int(value)) if value == int(value) else str(value)


def extract_figures(text: str) -> set[str]:
    """Figures in a *claim* that must be backed by a source.

    Kept: any number with a currency, scale or unit; any number of two or more
    digits; any number that follows a structural word ("Section 12"). A bare
    single digit is ignored because it is usually a list marker.
    """
    figures: set[str] = set()
    for m in _FIGURE_RE.finditer(text):
        number = m.group("number").rstrip(",")
        digits = number.replace(",", "").replace(".", "")
        qualified = bool(m.group("currency") or m.group("scale") or m.group("unit"))
        if qualified or len(digits) >= 2:
            figures.add(_canonical(number, m.group("scale")))
    for m in _SECTION_REF_RE.finditer(text):
        figures.add(_canonical(m.group(1)))
    return figures


def source_figures(text: str) -> set[str]:
    """Every figure a *source* could back: all numbers, scaled forms, number words."""
    figures: set[str] = set()
    for m in _FIGURE_RE.finditer(text):
        number = m.group("number").rstrip(",")
        figures.add(_canonical(number))
        if m.group("scale"):
            figures.add(_canonical(number, m.group("scale")))
    for m in _NUMBER_WORD_RE.finditer(text):
        figures.add(str(_NUMBER_WORDS[m.group(1).lower()]))
    return figures


def _claim_weight(claim: str) -> float:
    """Claims that state a figure or a section are higher stakes: weigh them double."""
    return 2.0 if extract_figures(claim) else 1.0


def _split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r"^[\s\-\*•]+", "", text.strip())
    cleaned = re.sub(r"^\d{1,2}[.)]\s+", "", cleaned)
    parts = re.split(r"(?<=[.!?;])\s+(?=[A-Z(\[])", cleaned)
    return [p.strip() for p in parts if p.strip()]


def extract_claim_records(answer: str) -> tuple[list[dict], int]:
    """Split an answer into claims. Returns (claims, abstention_count).

    Each claim is ``{"text", "citations"}`` with citation markers removed from
    the text. Skipped: section headers, the Key References bibliography,
    fragments under four words, and sentences that say the passages do not
    cover something (counted separately as abstentions).
    """
    claims: list[dict] = []
    abstentions = 0
    in_references = False
    for raw_line in answer.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _HEADER_RE.match(line):
            in_references = bool(_REFERENCES_HEADER_RE.match(line))
            continue
        if in_references:
            continue
        line = re.sub(r"\*\*|__", "", line)
        for sentence in _split_sentences(line):
            text = strip_citations(sentence)
            if len(_WORD_RE.findall(text)) < 4:
                continue
            if _ABSTENTION_RE.search(text):
                abstentions += 1
                continue
            claims.append({"text": text, "citations": extract_citations(sentence)})
    return claims, abstentions


def extract_claims(answer: str) -> list[str]:
    """The claim texts of an answer (see :func:`extract_claim_records`)."""
    return [c["text"] for c in extract_claim_records(answer)[0]]


def build_claim_verdicts(
    claims: list[str],
    units: list[dict],
    claim_vecs: list[list[float]],
    unit_vecs: list[list[float]],
    threshold: float,
    claim_citations: list[list[int]] | None = None,
    known_figures: set[str] | None = None,
) -> list[dict]:
    """Decide each claim's status against the source units (pure function).

    ``units`` are source passages, each ``{"text", "source_index", "source_title"}``
    with vectors index-aligned in ``unit_vecs``. ``claim_citations`` are the
    1-based passage numbers each claim cites. ``known_figures`` is the set of
    figures present anywhere in the retrieved passages; when it is None the
    figure check is skipped.
    """
    verdicts: list[dict] = []
    for i, (claim, cvec) in enumerate(zip(claims, claim_vecs)):
        citations = claim_citations[i] if claim_citations else []
        cited_indices = {n - 1 for n in citations}

        best_score = -1.0
        best_unit: dict | None = None
        best_cited_score = -1.0
        for unit, uvec in zip(units, unit_vecs):
            combined = 0.8 * _cosine(cvec, uvec) + 0.2 * _lexical_overlap(claim, unit["text"])
            if combined > best_score:
                best_score, best_unit = combined, unit
            if unit["source_index"] in cited_indices and combined > best_cited_score:
                best_cited_score = combined

        semantic_ok = best_unit is not None and best_score >= threshold
        missing: list[str] = []
        if known_figures is not None:
            missing = sorted(extract_figures(claim) - known_figures)

        if semantic_ok and not missing:
            status = "supported"
        elif semantic_ok:
            status = "partial"
        else:
            status = "unsupported"

        verdicts.append(
            {
                "claim": claim,
                "status": status,
                "verified": status == "supported",
                "similarity": round(max(best_score, 0.0), 4),
                "weight": _claim_weight(claim),
                "source_index": best_unit["source_index"] if semantic_ok and best_unit else None,
                "source_title": best_unit["source_title"] if semantic_ok and best_unit else None,
                "supporting_span": best_unit["text"] if semantic_ok and best_unit else None,
                "citations": citations,
                "citation_supported": (best_cited_score >= threshold) if citations else None,
                "missing_figures": missing,
            }
        )
    return verdicts


def aggregate_grounding(verdicts: list[dict], abstentions: int = 0) -> dict:
    """Roll per-claim verdicts into an overall groundedness score (pure function)."""
    if not verdicts:
        return {
            "score": 0.0,
            "level": "low",
            "verified_claims": 0,
            "partial_claims": 0,
            "unsupported_claims": 0,
            "total_claims": 0,
            "abstentions": abstentions,
            "citation_coverage": None,
            "citation_precision": None,
            "claims": [],
        }

    total_weight = sum(v["weight"] for v in verdicts)
    earned = sum(v["weight"] * _STATUS_CREDIT[v.get("status", "supported" if v["verified"] else "unsupported")] for v in verdicts)
    score = round(earned / total_weight, 3) if total_weight else 0.0

    if score >= 0.75:
        level = "high"
    elif score >= 0.4:
        level = "medium"
    else:
        level = "low"

    cited = [v for v in verdicts if v.get("citations")]
    return {
        "score": score,
        "level": level,
        "verified_claims": sum(1 for v in verdicts if v["verified"]),
        "partial_claims": sum(1 for v in verdicts if v.get("status") == "partial"),
        "unsupported_claims": sum(1 for v in verdicts if v.get("status") == "unsupported"),
        "total_claims": len(verdicts),
        "abstentions": abstentions,
        # Share of claims that carry at least one citation.
        "citation_coverage": round(len(cited) / len(verdicts), 3),
        # Of the cited claims, the share whose cited passage actually supports them.
        "citation_precision": (
            round(sum(1 for v in cited if v.get("citation_supported")) / len(cited), 3) if cited else None
        ),
        "claims": verdicts,
    }


def _source_units(sources: list[dict]) -> list[dict]:
    """Break each passage into sentences and adjacent sentence pairs.

    Pairs matter because an answer sentence often restates two source sentences
    at once (a rule and its threshold, for example).
    """
    units: list[dict] = []
    for idx, src in enumerate(sources):
        title = src.get("source_title", "Unknown")
        sentences = [
            s for s in _split_sentences(src.get("text", "")) if len(_WORD_RE.findall(s)) >= 4
        ]
        for i, sentence in enumerate(sentences):
            units.append({"text": sentence, "source_index": idx, "source_title": title})
            if i + 1 < len(sentences):
                units.append(
                    {"text": f"{sentence} {sentences[i + 1]}", "source_index": idx, "source_title": title}
                )
    return units


def _figures_in_sources(sources: list[dict]) -> set[str]:
    figures: set[str] = set()
    for src in sources:
        figures |= source_figures(src.get("text", ""))
        # The instrument's own name and year are legitimately citable.
        figures |= source_figures(f"{src.get('source_title', '')} {src.get('year', '')} {src.get('section') or ''}")
    return figures


def verify_grounding(answer: str, sources: list[dict], threshold: float | None = None) -> dict:
    """Verify an answer's claims against its retrieved passages.

    Embeds claims and source units with the shared bi-encoder and delegates the
    decision to the pure core. If there is nothing to verify, or embedding fails,
    it returns an empty low result: grounding must never break the answer path.
    """
    if threshold is None:
        threshold = settings.grounding_threshold

    records, abstentions = extract_claim_records(answer)
    units = _source_units(sources)
    if not records or not units:
        return aggregate_grounding([], abstentions)

    claims = [r["text"] for r in records]
    try:
        from backend.ingestion.embedder import embed_texts

        claim_vecs = embed_texts(claims)
        unit_vecs = embed_texts([u["text"] for u in units])
    except Exception as e:
        logger.error("grounding_embedding_failed", error=str(e))
        return aggregate_grounding([], abstentions)

    verdicts = build_claim_verdicts(
        claims,
        units,
        claim_vecs,
        unit_vecs,
        threshold,
        claim_citations=[r["citations"] for r in records],
        known_figures=_figures_in_sources(sources),
    )
    result = aggregate_grounding(verdicts, abstentions)
    logger.info(
        "grounding_complete",
        total_claims=result["total_claims"],
        supported=result["verified_claims"],
        partial=result["partial_claims"],
        unsupported=result["unsupported_claims"],
        score=result["score"],
    )
    return result
