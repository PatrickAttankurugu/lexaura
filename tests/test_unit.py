"""Unit tests for LEXAURA backend components.

These tests do NOT require a running server or Qdrant instance.
"""

import pytest

# --- Category Classification ------------------------------------------------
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


# --- Chunking ----------------------------------------------------------------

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


# --- Context Building -------------------------------------------------------

from backend.generation.generator import build_context


def test_build_context():
    sources = [
        {"source_title": "Doc A", "country": "Nigeria", "year": 2022, "text": "Content A"},
        {"source_title": "Doc B", "country": "Ghana", "year": 2018, "text": "Content B"},
    ]
    ctx = build_context(sources)
    assert "[1] Doc A (Nigeria, 2022)" in ctx
    assert "[2] Doc B (Ghana, 2018)" in ctx
    assert "Content A" in ctx
    assert "Content B" in ctx


def test_build_context_shows_locator_and_provenance():
    sources = [
        {
            "source_title": "Doc A", "country": "Nigeria", "year": 2022, "text": "Content A",
            "page": 14, "section": "Section 12", "provenance": "synthetic_fallback",
        },
    ]
    ctx = build_context(sources, start=3)
    assert ctx.startswith("[3] Doc A (Nigeria, 2022) | Section 12, p. 14")
    assert "synthetic summary" in ctx


# --- Keyword Scoring --------------------------------------------------------

from backend.retrieval.bm25 import BM25Index, tokenize


def test_tokenize_removes_stop_words():
    tokens = tokenize("What are the KYC requirements for banks in Nigeria?")
    assert "what" not in tokens
    assert "the" not in tokens
    assert {"kyc", "requirements", "banks", "nigeria"} <= set(tokens)


def test_tokenize_lowercases():
    assert {"cbn", "aml"} <= set(tokenize("CBN AML Regulations"))


def _toy_index() -> BM25Index:
    return BM25Index([
        {"id": "a", "country": "Nigeria", "text": "The KYC requirements for banks in Nigeria include BVN verification."},
        {"id": "b", "country": "Ghana", "text": "Accountable institutions in Ghana file suspicious transaction reports with the FIC."},
        {"id": "c", "country": "Nigeria", "text": "The weather in Lagos is warm for most of the year."},
    ])


def test_bm25_ranks_relevant_document_first():
    hits = _toy_index().search("KYC requirements Nigeria banks")
    assert hits[0][0]["id"] == "a"
    assert hits[0][1] > 0


def test_bm25_finds_exact_term_anywhere_in_corpus():
    hits = _toy_index().search("FIC")
    assert [h[0]["id"] for h in hits] == ["b"]


def test_bm25_country_filter():
    hits = _toy_index().search("suspicious transaction reports", country="Nigeria")
    assert all(h[0]["country"] == "Nigeria" for h in hits)


def test_bm25_no_match_and_empty_index():
    assert _toy_index().search("zzzz qqqq") == []
    assert BM25Index([]).search("kyc") == []


# --- Source Deduplication ----------------------------------------------------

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


# --- Jurisdiction Validation -------------------------------------------------

from backend.retrieval.retriever import JURISDICTION_MAP, VALID_JURISDICTIONS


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


# --- Fallback Content -------------------------------------------------------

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


# --- Regulatory Sources -----------------------------------------------------

from backend.data.regulatory_sources import REGULATORY_DOCS


def test_regulatory_docs_structure():
    for doc in REGULATORY_DOCS:
        assert "title" in doc
        assert "url" in doc
        assert doc["url"].startswith(("https://", "local://")), f"URL should be https or local: {doc['url']}"
        assert "country" in doc
        assert "body" in doc
        assert "year" in doc
        assert isinstance(doc["year"], int)


# --- Prompts -----------------------------------------------------------------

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


# --- Pydantic Models --------------------------------------------------------

from pydantic import ValidationError

from backend.models import HealthResponse, QueryRequest, SourceDocument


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
        status="ok", documents_indexed=40, chunks_indexed=7000, model="gemini-2.5-flash",
        llm_configured=True, vector_db="qdrant", vector_db_mode="embedded",
        environment="development", version="3.0.0",
    )
    assert h.status == "ok"


# --- Config ------------------------------------------------------------------

from backend.config import settings


def test_settings_defaults():
    assert settings.qdrant_port == 6333
    assert settings.vector_size == 384
    assert settings.chunk_size == 900
    assert settings.chunk_overlap == 150
    assert settings.top_k == 5
    assert settings.max_question_length == 500
    assert settings.embedding_model == "all-MiniLM-L6-v2"
    assert settings.collection_name == "lexaura_regulations"


# --- Risk Classification ----------------------------------------------------

from backend.generation.generator import classify_risk


@pytest.mark.parametrize(
    "question, expected",
    [
        ("What are the sanctions violation penalties?", "critical"),
        ("How does terrorism financing affect compliance?", "critical"),
        ("What are PEP due diligence requirements?", "high"),
        ("What happens with money laundering non-compliance?", "high"),
        ("What are the STR filing requirements?", "high"),
        ("What are the KYC requirements for banks?", "medium"),
        ("What is the reporting threshold for CTR?", "medium"),
        ("What is the general compliance overview?", "low"),
        ("Tell me about regulation in Africa", "medium"),  # default
    ],
)
def test_classify_risk(question: str, expected: str):
    result = classify_risk(question)
    assert result == expected, f"Expected '{expected}' for '{question}', got '{result}'"


# --- Confidence Scoring -----------------------------------------------------

from backend.generation.generator import compute_confidence


def test_compute_confidence_high():
    sources = [
        {"source_title": "Doc A", "country": "Nigeria", "year": 2022, "relevance_score": 0.9},
        {"source_title": "Doc B", "country": "Nigeria", "year": 2020, "relevance_score": 0.85},
        {"source_title": "Doc C", "country": "Nigeria", "year": 2021, "relevance_score": 0.75},
    ]
    answer = "Banks must verify identity [1]. Records are kept for five years [2]. PEPs need senior approval [1][3]. Reports go to the NFIU [2]. Thresholds apply [3]. Training is required [1]. Audits are annual [2]."
    result = compute_confidence("KYC requirements in Nigeria", sources, answer, "nigeria")
    assert result["level"] == "high"
    assert result["overall"] >= 0.7
    assert 0 <= result["source_coverage"] <= 1
    assert 0 <= result["citation_density"] <= 1
    assert 0 <= result["jurisdiction_match"] <= 1


def test_compute_confidence_jurisdiction_all():
    sources = [
        {"source_title": "Doc A", "country": "Nigeria", "year": 2022, "relevance_score": 0.6},
    ]
    result = compute_confidence("General question", sources, "Short answer", "all")
    assert result["jurisdiction_match"] == 1.0


def test_compute_confidence_no_citations():
    sources = [
        {"source_title": "Doc A", "country": "Ghana", "year": 2020, "relevance_score": 0.3},
    ]
    result = compute_confidence("Something", sources, "A vague answer with no citations.", "ghana")
    assert result["citation_density"] == 0.0


# --- Follow-up Generation ---------------------------------------------------

from backend.generation.generator import generate_follow_ups


def test_follow_ups_returns_list():
    result = generate_follow_ups("What are KYC requirements?", "KYC")
    assert isinstance(result, list)
    assert len(result) <= 3
    assert all(isinstance(q, str) for q in result)


def test_follow_ups_category_specific():
    kyc_result = generate_follow_ups("What are KYC requirements?", "KYC")
    aml_result = generate_follow_ups("What is AML compliance?", "AML")
    # Different categories should give different follow-ups
    assert kyc_result != aml_result


def test_follow_ups_filters_similar():
    result = generate_follow_ups("What are the penalties for AML non-compliance?", "Penalties")
    for q in result:
        # None should be a near-duplicate of the original
        assert q.lower() != "what are the penalties for aml non-compliance?"


def test_follow_ups_unknown_category():
    result = generate_follow_ups("Random question", "UnknownCategory")
    assert isinstance(result, list)
    assert len(result) > 0


# --- Query Expansion --------------------------------------------------------

from backend.retrieval.retriever import expand_query


def test_expand_query_kyc():
    expanded = expand_query("What are KYC requirements?")
    assert "know your customer" in expanded.lower()
    assert "customer due diligence" in expanded.lower()


def test_expand_query_synonym_reverse():
    expanded = expand_query("What is customer due diligence?")
    assert "kyc" in expanded.lower()


def test_expand_query_no_match():
    original = "What is the weather like?"
    expanded = expand_query(original)
    assert expanded == original


def test_expand_query_multiple_terms():
    expanded = expand_query("KYC and AML requirements for PEP screening")
    assert "know your customer" in expanded.lower()
    assert "anti-money laundering" in expanded.lower()
    assert "politically exposed person" in expanded.lower()


# --- Comparison Models ------------------------------------------------------

from backend.models import CompareRequest, CompareResponse, ConfidenceBreakdown


def test_compare_request_valid():
    req = CompareRequest(topic="AML requirements", jurisdictions=["nigeria", "ghana"])
    assert req.top_k == 3
    assert len(req.jurisdictions) == 2


def test_compare_request_rejects_single_jurisdiction():
    with pytest.raises(ValidationError):
        CompareRequest(topic="AML", jurisdictions=["nigeria"])


def test_compare_request_rejects_too_many():
    with pytest.raises(ValidationError):
        CompareRequest(topic="AML", jurisdictions=["nigeria", "ghana", "kenya", "south_africa", "international", "all"])


def test_confidence_breakdown_model():
    cb = ConfidenceBreakdown(
        source_coverage=0.8, citation_density=0.6,
        jurisdiction_match=1.0, overall=0.78, level="high",
    )
    assert cb.overall == 0.78
    assert cb.level == "high"


def test_compare_response_model():
    res = CompareResponse(
        topic="AML", jurisdictions=["nigeria", "ghana"], synthesis="Text [1].",
        sources=[], sources_by_jurisdiction={"nigeria": 0, "ghana": 0}, processing_time_ms=5,
    )
    assert res.jurisdictions == ["nigeria", "ghana"]
    assert res.grounding is None


# --- Whole-word keyword matching ---------------------------------------------

from backend.retrieval.retriever import contains_term


def test_contains_term_rejects_substrings():
    # "nin" is inside "opening", "str" inside "restrictions", "fic" inside "specific".
    assert not contains_term("requirements for opening an account", "nin")
    assert not contains_term("what restrictions apply", "str")
    assert not contains_term("a specific rule", "fic")


def test_contains_term_accepts_words_plurals_and_phrases():
    assert contains_term("what are the str filing rules", "str")
    assert contains_term("rules for peps in nigeria", "pep")
    assert contains_term("define beneficial owner here", "beneficial owner")


def test_expand_query_does_not_fire_on_substrings():
    question = "What are the requirements for opening a specific account?"
    assert expand_query(question) == question
