"""Inline citation parsing and validation.

The prompt asks the model to end every factual sentence with ``[n]`` markers
that point at the numbered passages. This module reads those markers back and
checks them: a citation of a passage number that was never supplied is a
fabricated reference, and an answer with no markers at all cannot be traced.
"""

from __future__ import annotations

import re

# [1], [2, 4], [3;5] and the "[Source 2]" variant some models produce.
_CITATION_RE = re.compile(
    r"\[\s*(?:sources?|passages?)?\s*(\d{1,2}(?:\s*[,;]\s*\d{1,2})*)\s*\]", re.IGNORECASE
)


def extract_citations(text: str) -> list[int]:
    """Return every cited passage number (1-based) in order of appearance."""
    numbers: list[int] = []
    for match in _CITATION_RE.finditer(text):
        numbers.extend(int(n) for n in re.findall(r"\d+", match.group(1)))
    return numbers


def strip_citations(text: str) -> str:
    """Remove citation markers and tidy the spacing they leave behind."""
    cleaned = _CITATION_RE.sub("", text)
    cleaned = re.sub(r"\s+([.,;:])", r"\1", cleaned)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


def analyze_citations(answer: str, num_sources: int) -> dict:
    """Summarise how an answer uses its citations.

    Returns the valid passage numbers cited, any out-of-range numbers (a
    fabricated reference), the passages never cited, and the marker count.
    """
    cited = extract_citations(answer)
    valid = sorted({n for n in cited if 1 <= n <= num_sources})
    invalid = sorted({n for n in cited if not 1 <= n <= num_sources})
    return {
        "total_markers": len(cited),
        "cited_sources": valid,
        "invalid_citations": invalid,
        "uncited_sources": [n for n in range(1, num_sources + 1) if n not in valid],
    }
