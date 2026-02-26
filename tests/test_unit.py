"""Unit tests for LEXAURA backend components.

These tests do NOT require a running server or Qdrant instance.
"""

import pytest


# ─── Category Classification ────────────────────────────────────────────────

from backend.generation.generator import classify_query


@pytest.mark.parametrize(
    "question, expected",
    [
        ("What are CBN's KYC requirements for corporate accounts?", "KYC"),
        ("What are the customer due diligence requirements in Nigeria?", "KYC"),
        ("What enhanced due diligence applies to PEPs in Nigeria?", "KYC"),
        ("Anti-money laundering compliance framework in Ghana", "AML"),
        ("Which countries are on the FATF greylist?", "AML"),
        ("What is the threshold for filing a suspicious transaction report?", "Reporting"),
        ("What are the STR filing requirements with NFIU?", "Reporting"),
        ("What are the penalties for AML non-compliance?", "Penalties"),
        ("What are the sanctions screening requirements?", "Sanctions"),
        ("What are the digital identity and e-KYC requirements for mobile money?", "Digital Identity"),
        ("What are the capital requirements for banks?", "Credit Risk"),
        ("Tell me about African financial regulation", "General"),
    ],
)
def test_classify_query(question: str, expected: str):
    result = classify_query(question)
    assert result == expected, f"Expected '{expected}' for '{question}', got '{result}'"


# ─── Chunking ────────────────────────────────────────────────────────────────

from backend.ingestion.chunker import chunk_document


def test_chunk_document_basic():
    text = "Section 1: Introduction.\n\n" + "This is a test paragraph. " * 50 + "\n\nSection 2: Details.\n\n" + "More detailed content here. " * 50
    metadata = {
        "source_title": "Test Doc",
        "regulatory_body": "Test Body",
        "country": "Nigeria",
        "year": 2022,
        "category": "Test",
        "url": "https://example.com",
    }
    chunks = chunk_document(text, metadata)
    assert len(chunks) > 1, "Long text should produce multiple chunks"
    for chunk in chunks:
        assert "text" in chunk
        assert "metadata" in chunk
        assert chunk["metadata"]["source_title"] == "Test Doc"
        assert chunk["metadata"]["country"] == "Nigeria"
        assert "chunk_index" in chunk["metadata"]
        assert "total_chunks" in chunk["metadata"]


def test_chunk_document_preserves_metadata():
    text = "Short text for testing."
    metadata = {"source_title": "Short", "regulatory_body": "Test", "country": "Ghana", "year": 2020, "category": "AML", "url": ""}
    chunks = chunk_document(text, metadata)
    assert len(chunks) == 1
    assert chunks[0]["metadata"]["total_chunks"] == 1
    assert chunks[0]["metadata"]["chunk_index"] == 0


def test_chunk_document_empty_text():
    chunks = chunk_document("", {"source_title": "Empty", "regulatory_body": "", "country": "", "year": 0, "category": "", "url": ""})
    assert len(chunks) == 0


# ─── Context Building ───────────────────────────────────────────────────────

from backend.generation.generator import build_context


def test_build_context():
    sources = [
        {"source_title": "Doc A", "country": "Nigeria", "year": 2022, "text": "Content A"},
        {"source_title": "Doc B", "country": "Ghana", "year": 2018, "text": "Content B"},
    ]
    ctx = build_context(sources)
    assert "[Source 1: Doc A (Nigeria, 2022)]" in ctx
    assert "[Source 2: Doc B (Ghana, 2018)]" in ctx
    assert "Content A" in ctx
    assert "Content B" in ctx
    assert "---" in ctx


# ─── Keyword Scoring ────────────────────────────────────────────────────────

from backend.retrieval.retriever import _tokenize, _keyword_score


def test_tokenize_removes_stop_words():
    tokens = _tokenize("What are the KYC requirements for banks in Nigeria?")
    assert "what" not in tokens
    assert "are" not in tokens
    assert "the" not in tokens
    assert "kyc" in tokens
    assert "requirements" in tokens
    assert "banks" in tokens
    assert "nigeria" in tokens


def test_tokenize_lowercases():
    tokens = _tokenize("CBN AML Regulations")
    assert "cbn" in tokens
    assert "aml" in tokens


def test_keyword_score_relevant():
    query_tokens = _tokenize("KYC requirements Nigeria banks")
    text = "The KYC requirements for banks in Nigeria include BVN verification and customer due diligence."
    score = _keyword_score(query_tokens, text)
    assert score > 0


def test_keyword_score_irrelevant():
    query_tokens = _tokenize("KYC requirements Nigeria banks")
    text = "The weather in Paris is lovely this time of year."
    score = _keyword_score(query_tokens, text)
    assert score == 0.0


def test_keyword_score_empty():
    assert _keyword_score([], "some text") == 0.0
    assert _keyword_score(["kyc"], "") == 0.0


# ─── Source Deduplication ────────────────────────────────────────────────────

from backend.retrieval.retriever import _deduplicate_sources


def test_deduplicate_limits_per_doc():
    candidates = [
        {"source_title": "Doc A", "relevance_score": 0.9},
        {"source_title": "Doc A", "relevance_score": 0.85},
        {"source_title": "Doc A", "relevance_score": 0.8},
        {"source_title": "Doc A", "relevance_score": 0.75},
        {"source_title": "Doc B", "relevance_score": 0.7},
        {"source_title": "Doc B", "relevance_score": 0.65},
    ]
    result = _deduplicate_sources(candidates, top_k=5)
    assert len(result) <= 5
    doc_a_count = sum(1 for r in result if r["source_title"] == "Doc A")
    assert doc_a_count <= 3  # max_per_doc = ceil(5 * 0.6) = 3


def test_deduplicate_preserves_diversity():
    candidates = [
        {"source_title": "Doc A", "relevance_score": 0.9},
        {"source_title": "Doc B", "relevance_score": 0.85},
        {"source_title": "Doc C", "relevance_score": 0.8},
    ]
    result = _deduplicate_sources(candidates, top_k=3)
    titles = {r["source_title"] for r in result}
    assert titles == {"Doc A", "Doc B", "Doc C"}


# ─── Jurisdiction Validation ─────────────────────────────────────────────────

from backend.retrieval.retriever import VALID_JURISDICTIONS, JURISDICTION_MAP


def test_valid_jurisdictions():
    assert "all" in VALID_JURISDICTIONS
    assert "nigeria" in VALID_JURISDICTIONS
    assert "ghana" in VALID_JURISDICTIONS
    assert "kenya" in VALID_JURISDICTIONS
    assert "south_africa" in VALID_JURISDICTIONS
    assert "international" in VALID_JURISDICTIONS


def test_jurisdiction_map_values():
    assert JURISDICTION_MAP["all"] is None
    assert JURISDICTION_MAP["nigeria"] == "Nigeria"
    assert JURISDICTION_MAP["international"] == "International"


# ─── Fallback Content ───────────────────────────────────────────────────────

from backend.data.fallback_content import FALLBACK_DOCUMENTS


def test_fallback_documents_exist():
    assert len(FALLBACK_DOCUMENTS) >= 7, "Should have at least 7 fallback documents"


def test_fallback_documents_have_required_fields():
    required_fields = {"title", "country", "body", "category", "year", "content"}
    for doc in FALLBACK_DOCUMENTS:
        missing = required_fields - set(doc.keys())
        assert not missing, f"Document '{doc.get('title', 'unknown')}' missing fields: {missing}"


def test_fallback_documents_have_substantive_content():
    for doc in FALLBACK_DOCUMENTS:
        assert len(doc["content"]) > 200, f"Document '{doc['title']}' content too short ({len(doc['content'])} chars)"


def test_fallback_covers_key_jurisdictions():
    countries = {doc["country"] for doc in FALLBACK_DOCUMENTS}
    assert "Nigeria" in countries
    assert "Ghana" in countries
    assert "South Africa" in countries
    assert "International" in countries


# ─── Regulatory Sources ─────────────────────────────────────────────────────

from backend.data.regulatory_sources import REGULATORY_DOCS


def test_regulatory_docs_structure():
    for doc in REGULATORY_DOCS:
        assert "title" in doc
        assert "url" in doc
        assert doc["url"].startswith("https://"), f"URL should be https: {doc['url']}"
        assert "country" in doc
        assert "body" in doc
        assert "year" in doc
        assert isinstance(doc["year"], int)


# ─── Prompts ─────────────────────────────────────────────────────────────────

from backend.generation.prompts import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE


def test_system_prompt_has_key_elements():
    assert "LEXAURA" in SYSTEM_PROMPT
    assert "Direct Answer" in SYSTEM_PROMPT
    assert "Regulatory Requirements" in SYSTEM_PROMPT
    assert "Compliance Implications" in SYSTEM_PROMPT
    assert "Key References" in SYSTEM_PROMPT


def test_user_prompt_template_has_placeholders():
    assert "{question}" in USER_PROMPT_TEMPLATE
    assert "{jurisdiction}" in USER_PROMPT_TEMPLATE
    assert "{context}" in USER_PROMPT_TEMPLATE


def test_user_prompt_template_formats():
    prompt = USER_PROMPT_TEMPLATE.format(
        question="test question",
        jurisdiction="nigeria",
        context="test context",
    )
    assert "test question" in prompt
    assert "nigeria" in prompt
    assert "test context" in prompt


# ─── Pydantic Models ────────────────────────────────────────────────────────

from backend.models import QueryRequest, QueryResponse, SourceDocument, HealthResponse
from pydantic import ValidationError


def test_query_request_valid():
    req = QueryRequest(question="What are KYC requirements?")
    assert req.jurisdiction == "all"
    assert req.top_k == 5


def test_query_request_rejects_empty_question():
    with pytest.raises(ValidationError):
        QueryRequest(question="")


def test_query_request_rejects_long_question():
    with pytest.raises(ValidationError):
        QueryRequest(question="x" * 501)


def test_query_request_top_k_bounds():
    with pytest.raises(ValidationError):
        QueryRequest(question="test", top_k=0)
    with pytest.raises(ValidationError):
        QueryRequest(question="test", top_k=21)


def test_source_document():
    src = SourceDocument(
        title="Test", body="CBN", country="Nigeria", year=2022,
        snippet="test snippet", relevance_score=0.85,
    )
    assert src.title == "Test"
    assert src.relevance_score == 0.85


def test_health_response():
    h = HealthResponse(
        status="ok", documents_indexed=100, model="gemini-2.5-flash",
        vector_db="qdrant", environment="development",
    )
    assert h.status == "ok"


# ─── Config ──────────────────────────────────────────────────────────────────

from backend.config import settings


def test_settings_defaults():
    assert settings.qdrant_port == 6333
    assert settings.vector_size == 384
    assert settings.chunk_size == 800
    assert settings.chunk_overlap == 150
    assert settings.top_k == 5
    assert settings.max_question_length == 500
    assert settings.embedding_model == "all-MiniLM-L6-v2"
    assert settings.collection_name == "lexaura_regulations"
