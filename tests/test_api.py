"""API-level tests for LEXAURA using FastAPI TestClient.

These test the HTTP layer (validation, routing, error handling) without
requiring Qdrant or Gemini. We mock the backend services.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """Create a test client with mocked dependencies."""
    with (
        patch("backend.main.get_qdrant_client") as mock_qdrant,
        patch("backend.main.get_collection_count", return_value=200),
        patch("backend.main.run_ingestion", new_callable=AsyncMock),
    ):
        mock_client = MagicMock()
        mock_qdrant.return_value = mock_client

        # Import after patching to get the patched lifespan
        from backend.main import app, ingestion_status
        ingestion_status["running"] = False
        ingestion_status["completed"] = True

        with TestClient(app) as tc:
            yield tc


def test_health_endpoint(client):
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["vector_db"] == "qdrant"
    assert "model" in data


def test_query_rejects_empty_question(client):
    res = client.post("/api/query", json={"question": ""})
    assert res.status_code == 422


def test_query_rejects_long_question(client):
    res = client.post("/api/query", json={"question": "x" * 501})
    assert res.status_code == 422


def test_query_rejects_invalid_top_k(client):
    res = client.post("/api/query", json={"question": "test", "top_k": 0})
    assert res.status_code == 422
    res = client.post("/api/query", json={"question": "test", "top_k": 21})
    assert res.status_code == 422


def test_query_rejects_invalid_jurisdiction(client):
    with patch("backend.main.aretrieve", new_callable=AsyncMock):
        res = client.post("/api/query", json={"question": "test", "jurisdiction": "invalid_country"})
        assert res.status_code == 422
        assert "Invalid jurisdiction" in res.json()["detail"]


@patch("backend.main.aretrieve", new_callable=AsyncMock, return_value=[])
def test_query_returns_404_no_sources(mock_retrieve, client):
    res = client.post("/api/query", json={"question": "something obscure"})
    assert res.status_code == 404


@patch("backend.main.generate_answer", new_callable=AsyncMock, return_value="Test answer content here")
@patch(
    "backend.main.aretrieve",
    new_callable=AsyncMock,
    return_value=[
        {
            "text": "Regulatory text about KYC...",
            "source_title": "CBN Regulations",
            "regulatory_body": "CBN",
            "country": "Nigeria",
            "year": 2022,
            "category": "KYC",
            "url": "https://example.com",
            "relevance_score": 0.85,
        }
    ],
)
def test_query_success(mock_retrieve, mock_generate, client):
    res = client.post("/api/query", json={
        "question": "What are KYC requirements?",
        "jurisdiction": "nigeria",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["answer"] == "Test answer content here"
    assert len(data["sources"]) == 1
    assert data["sources"][0]["title"] == "CBN Regulations"
    assert data["category"] == "KYC"
    assert data["jurisdiction_filter"] == "nigeria"
    assert "processing_time_ms" in data


_MOCK_SOURCES = [
    {
        "text": "Financial institutions shall verify customer identity before opening an account. The CTR threshold is NGN 5,000,000 per transaction.",
        "source_title": "CBN Regulations",
        "regulatory_body": "CBN",
        "country": "Nigeria",
        "year": 2022,
        "category": "KYC",
        "url": "https://example.com",
        "provenance": "official_document",
        "relevance_score": 0.85,
    }
]


@patch("backend.main.generate_answer", new_callable=AsyncMock,
       return_value="Financial institutions shall verify customer identity before opening an account.")
@patch("backend.main.aretrieve", new_callable=AsyncMock, return_value=_MOCK_SOURCES)
def test_query_includes_grounding(mock_retrieve, mock_generate, client):
    res = client.post("/api/query", json={"question": "What are KYC requirements?", "jurisdiction": "nigeria"})
    assert res.status_code == 200
    data = res.json()
    assert data["grounding"] is not None
    assert {"score", "level", "verified_claims", "total_claims", "claims"} <= set(data["grounding"])
    # Confidence now carries the real groundedness signal.
    assert data["confidence"]["groundedness"] is not None


@patch("backend.main.generate_answer", new_callable=AsyncMock, return_value="An answer.")
@patch("backend.main.aretrieve_traced", new_callable=AsyncMock,
       return_value=(_MOCK_SOURCES, {"original_query": "q", "expanded_query": "q kyc", "candidates": [], "final_count": 1}))
def test_query_include_trace(mock_traced, mock_generate, client):
    res = client.post("/api/query", json={"question": "KYC?", "jurisdiction": "nigeria", "include_trace": True})
    assert res.status_code == 200
    data = res.json()
    assert data["trace"] is not None
    assert data["trace"]["expanded_query"] == "q kyc"
    mock_traced.assert_awaited_once()


def test_serve_frontend(client):
    res = client.get("/")
    assert res.status_code == 200


def test_stream_rejects_invalid_jurisdiction(client):
    with patch("backend.main.aretrieve", new_callable=AsyncMock):
        res = client.post("/api/query/stream", json={"question": "test", "jurisdiction": "mars"})
        assert res.status_code == 422
