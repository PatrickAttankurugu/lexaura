"""Smoke tests for LEXAURA demo queries.

These tests require a running app with Qdrant populated.
Run with: pytest tests/test_demo_queries.py -v
"""

import os

import httpx
import pytest

BASE_URL = os.getenv("LEXAURA_URL", "")

# Skipped unless LEXAURA_URL is set: these need a populated index and spend
# real LLM quota.  LEXAURA_URL=http://localhost:8000 pytest tests/test_demo_queries.py
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not BASE_URL, reason="set LEXAURA_URL to run the live smoke tests"),
]

DEMO_QUERIES = [
    {
        "question": "What are CBN's KYC requirements for opening a corporate bank account in Nigeria?",
        "jurisdiction": "nigeria",
        "expect_category": "KYC",
    },
    {
        "question": "Which African countries are currently on the FATF greylist and what are the compliance implications?",
        "jurisdiction": "all",
        "expect_category": "AML",
    },
    {
        "question": "What is the threshold for filing a suspicious transaction report in Ghana?",
        "jurisdiction": "ghana",
        "expect_category": "Reporting",
    },
    {
        "question": "What enhanced due diligence measures apply to Politically Exposed Persons in Nigeria?",
        "jurisdiction": "nigeria",
        "expect_category": "KYC",
    },
    {
        "question": "What are the penalties for AML compliance failures for Nigerian banks?",
        "jurisdiction": "nigeria",
        "expect_category": "AML",
    },
]


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=BASE_URL, timeout=60) as c:
        yield c


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["documents_indexed"] > 0
    assert data["vector_db"] == "qdrant"


@pytest.mark.parametrize("query", DEMO_QUERIES, ids=[q["question"][:40] for q in DEMO_QUERIES])
def test_demo_query(client, query):
    res = client.post("/api/query", json={
        "question": query["question"],
        "jurisdiction": query["jurisdiction"],
        "top_k": 5,
    })
    assert res.status_code == 200
    data = res.json()
    assert len(data["answer"]) > 100, "Answer too short"
    assert len(data["sources"]) > 0, "No sources returned"
    assert data["category"] == query["expect_category"], (
        f"Expected category '{query['expect_category']}', got '{data['category']}'"
    )


def test_jurisdiction_filter(client):
    """Verify that jurisdiction filtering affects results."""
    nigeria_res = client.post("/api/query", json={
        "question": "What are the KYC requirements?",
        "jurisdiction": "nigeria",
    })
    ghana_res = client.post("/api/query", json={
        "question": "What are the KYC requirements?",
        "jurisdiction": "ghana",
    })
    assert nigeria_res.status_code == 200
    assert ghana_res.status_code == 200

    ng_sources = {s["country"] for s in nigeria_res.json()["sources"]}
    gh_sources = {s["country"] for s in ghana_res.json()["sources"]}

    assert "Nigeria" in ng_sources, "Nigeria filter should return Nigerian sources"
    assert "Ghana" in gh_sources, "Ghana filter should return Ghanaian sources"


def test_category_classification(client):
    """Verify category classification works for different query types."""
    kyc_res = client.post("/api/query", json={"question": "KYC customer due diligence requirements"})
    aml_res = client.post("/api/query", json={"question": "Anti-money laundering compliance framework"})

    assert kyc_res.status_code == 200
    assert aml_res.status_code == 200
    assert kyc_res.json()["category"] == "KYC"
    assert aml_res.json()["category"] == "AML"


def test_invalid_jurisdiction(client):
    """Verify invalid jurisdiction returns 422."""
    res = client.post("/api/query", json={"question": "test", "jurisdiction": "mars"})
    assert res.status_code == 422


def test_streaming_endpoint(client):
    """Verify the streaming endpoint returns SSE data."""
    with httpx.Client(base_url=BASE_URL, timeout=60) as c:
        with c.stream("POST", "/api/query/stream", json={
            "question": "What are CBN KYC requirements?",
            "jurisdiction": "all",
        }) as res:
            assert res.status_code == 200
            events = []
            for line in res.iter_lines():
                if line.startswith("data: "):
                    events.append(line)
            assert len(events) > 2, "Expected multiple SSE events"
