"""Shared fixtures. Nothing here loads a model or needs a network."""

import hashlib
import math
import re

import pytest


def fake_embed_texts(texts: list[str], batch_size: int = 64) -> list[list[float]]:
    """Deterministic bag-of-words embedding: similar wording gives similar vectors."""
    vectors = []
    for text in texts:
        vec = [0.0] * 96
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % 96] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        vectors.append([v / norm for v in vec])
    return vectors


@pytest.fixture(autouse=True)
def _no_real_models(monkeypatch):
    """Replace the sentence-transformer with the fake for every test."""
    import backend.ingestion.embedder as embedder

    monkeypatch.setattr(embedder, "embed_texts", fake_embed_texts)
    monkeypatch.setattr(embedder, "embed_query", lambda text: fake_embed_texts([text])[0])


SOURCES = [
    {
        "id": "s1",
        "text": "Financial institutions shall verify customer identity before opening an account. "
                "The currency transaction report threshold is NGN 5,000,000 per transaction.",
        "source_title": "CBN Customer Due Diligence Regulations 2023",
        "regulatory_body": "Central Bank of Nigeria",
        "country": "Nigeria",
        "year": 2023,
        "category": "KYC",
        "url": "local://backend/data/pdfs/cbn_cdd_regulations_2023.pdf",
        "provenance": "official_document",
        "page": 14,
        "section": "Regulation 5",
        "relevance_score": 0.91,
        "rerank_score": 0.91,
    },
    {
        "id": "s2",
        "text": "A suspicious transaction report shall be filed with the NFIU within 24 hours.",
        "source_title": "NFIU Reporting Requirements",
        "regulatory_body": "NFIU",
        "country": "Nigeria",
        "year": 2022,
        "category": "Reporting",
        "url": "https://www.nfiu.gov.ng",
        "provenance": "synthetic_fallback",
        "page": None,
        "section": None,
        "relevance_score": 0.62,
        "rerank_score": 0.62,
    },
]


@pytest.fixture
def sources():
    return [dict(s) for s in SOURCES]
