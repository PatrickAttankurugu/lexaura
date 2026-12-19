"""In-memory Okapi BM25 index over the whole corpus.

This is the lexical half of hybrid retrieval. It is an independent recall path:
it searches every chunk, so it can surface a passage the embedding model ranked
nowhere (an exact section number, an acronym such as "POCAMLA", a currency
amount). The corpus is a few thousand chunks, so an inverted index in plain
Python answers a query in a few milliseconds and needs no extra service.

The index is built lazily from the vector store payloads and rebuilt after
ingestion.
"""

from __future__ import annotations

import math
import re
import threading
from collections import Counter

from backend.utils.logger import get_logger

logger = get_logger("bm25")

_STOP_WORDS = frozenset(
    "the a an is are was were be been being have has had do does did will would "
    "shall should may might can could of in to for on with at by from as into "
    "through during before after above below between and or but not no nor so "
    "yet both either neither each every all any few more most other some such "
    "what which who whom this that these those it its".split()
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens with stop words and single characters removed."""
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOP_WORDS and len(t) > 1]


class BM25Index:
    """Okapi BM25 with an inverted index.

    ``documents`` are payload dicts; each must contain ``text``. The index keeps
    the payloads so a hit can be returned without a second lookup.
    """

    def __init__(self, documents: list[dict], k1: float = 1.5, b: float = 0.75) -> None:
        self.documents = documents
        self.k1 = k1
        self.b = b
        self.doc_lengths: list[int] = []
        self.postings: dict[str, list[tuple[int, int]]] = {}

        for doc_idx, doc in enumerate(documents):
            tokens = tokenize(doc.get("text", ""))
            self.doc_lengths.append(len(tokens))
            for term, tf in Counter(tokens).items():
                self.postings.setdefault(term, []).append((doc_idx, tf))

        n = len(documents)
        self.avg_length = (sum(self.doc_lengths) / n) if n else 0.0
        # Lucene-style IDF: always positive, so common terms never subtract score.
        self.idf: dict[str, float] = {
            term: math.log(1.0 + (n - len(plist) + 0.5) / (len(plist) + 0.5))
            for term, plist in self.postings.items()
        }

    def __len__(self) -> int:
        return len(self.documents)

    def search(
        self, query: str, top_k: int = 30, country: str | None = None, official_only: bool = False
    ) -> list[tuple[dict, float]]:
        """Return up to ``top_k`` (payload, score) pairs, best first.

        ``official_only`` leaves out passages whose provenance is not an official document.
        """
        if not self.documents or self.avg_length == 0:
            return []
        scores: dict[int, float] = {}
        # A repeated query term should not count twice.
        for term in set(tokenize(query)):
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = self.idf[term]
            for doc_idx, tf in plist:
                norm = 1.0 - self.b + self.b * self.doc_lengths[doc_idx] / self.avg_length
                scores[doc_idx] = scores.get(doc_idx, 0.0) + idf * tf * (self.k1 + 1.0) / (tf + self.k1 * norm)

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        results: list[tuple[dict, float]] = []
        for doc_idx, score in ranked:
            doc = self.documents[doc_idx]
            if country and doc.get("country") != country:
                continue
            if official_only and doc.get("provenance", "official_document") != "official_document":
                continue
            results.append((doc, score))
            if len(results) >= top_k:
                break
        return results


_index: BM25Index | None = None
_index_lock = threading.Lock()


def get_bm25_index() -> BM25Index:
    """Return the corpus index, building it from the vector store on first use."""
    global _index
    with _index_lock:
        if _index is None:
            from backend.retrieval.vector_store import get_qdrant_client, scroll_all

            documents = scroll_all(get_qdrant_client(), with_text=True)
            if not documents:
                # Do not cache an empty index: ingestion may be about to fill it.
                return BM25Index([])
            _index = BM25Index(documents)
            logger.info("bm25_index_built", documents=len(documents), terms=len(_index.postings))
        return _index


def invalidate_bm25_index() -> None:
    """Drop the index so the next query rebuilds it (call after ingestion)."""
    global _index
    with _index_lock:
        _index = None
