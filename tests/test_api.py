"""API tests with FastAPI's TestClient.

Qdrant, the retriever and the LLM are replaced with fakes, so these cover the
HTTP layer and the pipeline wiring: validation, fallbacks, SSE framing, caching,
admin auth and health states.
"""

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.config import settings
from backend.generation.llm_provider import LLMError, LLMResult, active_model_name
from backend.retrieval.retriever import RetrievalResult
from tests.conftest import SOURCES

GOOD_ANSWER = (
    "**Direct Answer**\n"
    "Financial institutions shall verify customer identity before opening an account [1].\n"
    "**Regulatory Requirements**\n"
    "- The currency transaction report threshold is NGN 5,000,000 per transaction [1].\n"
    "- A suspicious transaction report shall be filed with the NFIU within 24 hours [2].\n"
    "**Key References**\n"
    "- [1] CBN Customer Due Diligence Regulations 2023 (Nigeria, 2023)\n"
)

CORPUS = {"documents": 40, "chunks": 7000, "official_documents": 27, "synthetic_documents": 13, "items": []}


def _retrieval(abstain: bool = False, sources=None, trace=None) -> RetrievalResult:
    return RetrievalResult(
        sources=[dict(s) for s in (SOURCES if sources is None else sources)],
        abstain=abstain,
        top_score=0.001 if abstain else 0.91,
        timings_ms={"dense_ms": 5, "bm25_ms": 1, "rerank_ms": 40},
        trace=trace,
    )


@pytest.fixture
def client(monkeypatch):
    """A TestClient with a ready corpus, a configured LLM and an empty cache."""
    import backend.main as main

    monkeypatch.setattr(main, "get_qdrant_client", lambda: object())
    monkeypatch.setattr(main, "get_collection_count", lambda client: 7000)
    monkeypatch.setattr(main, "get_corpus_stats", lambda: CORPUS)
    monkeypatch.setattr(main, "_warm_models", lambda: None)
    monkeypatch.setattr(main, "llm_configured", lambda: True)
    monkeypatch.setattr("backend.pipeline.llm_configured", lambda: True)
    main._cache.clear()
    main.limiter.reset()
    main.ingestion_status.update(running=False, completed=True, error=None)
    with TestClient(main.app) as tc:
        yield tc


def _sse_events(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


# --- validation ----------------------------------------------------------------

def test_query_rejects_empty_question(client):
    assert client.post("/api/query", json={"question": ""}).status_code == 422


def test_query_rejects_long_question(client):
    assert client.post("/api/query", json={"question": "x" * 501}).status_code == 422


def test_query_rejects_invalid_top_k(client):
    assert client.post("/api/query", json={"question": "test", "top_k": 0}).status_code == 422
    assert client.post("/api/query", json={"question": "test", "top_k": 21}).status_code == 422


def test_query_rejects_invalid_jurisdiction(client):
    res = client.post("/api/query", json={"question": "test", "jurisdiction": "mars"})
    assert res.status_code == 422
    assert "Invalid jurisdiction" in res.json()["detail"]


def test_stream_rejects_invalid_jurisdiction(client):
    res = client.post("/api/query/stream", json={"question": "test", "jurisdiction": "mars"})
    assert res.status_code == 422


# --- /api/query ------------------------------------------------------------------

@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, return_value=LLMResult(GOOD_ANSWER, 900, 120))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_query_success_returns_verified_cited_answer(mock_retrieve, mock_generate, client):
    res = client.post("/api/query", json={"question": "What are KYC requirements?", "jurisdiction": "nigeria"})
    assert res.status_code == 200
    data = res.json()
    assert data["answer_mode"] == "generated"
    assert data["category"] == "KYC"
    assert data["usage"] == {"model": active_model_name(), "input_tokens": 900, "output_tokens": 120}
    # Sources carry the locator a reader needs to check the citation.
    first = data["sources"][0]
    assert first["page"] == 14 and first["section"] == "Regulation 5"
    assert first["url"] is None, "local:// paths are never exposed"
    assert data["sources"][1]["url"] == "https://www.nfiu.gov.ng"
    # Citations and grounding were computed.
    assert data["citations"]["cited_sources"] == [1, 2]
    assert data["citations"]["invalid_citations"] == []
    assert data["grounding"]["total_claims"] == 3
    assert data["grounding"]["verified_claims"] == 3
    assert data["grounding"]["citation_precision"] == 1.0
    assert data["confidence"]["groundedness"] == 1.0
    assert {"dense_ms", "rerank_ms", "generate_ms", "verify_ms"} <= set(data["timings_ms"])


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock,
       return_value=LLMResult("The currency transaction report threshold is NGN 9,000,000 per transaction [1].", 1, 1))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_query_flags_a_figure_that_is_not_in_the_sources(mock_retrieve, mock_generate, client):
    data = client.post("/api/query", json={"question": "CTR threshold?"}).json()
    claim = data["grounding"]["claims"][0]
    assert claim["status"] == "partial"
    assert claim["missing_figures"] == ["9000000"]
    assert data["grounding"]["verified_claims"] == 0


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, side_effect=LLMError("rate_limit", "429 quota"))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_query_falls_back_to_extractive_when_llm_is_rate_limited(mock_retrieve, mock_generate, client):
    res = client.post("/api/query", json={"question": "What is the STR filing deadline with the NFIU?"})
    assert res.status_code == 200
    data = res.json()
    assert data["answer_mode"] == "extractive"
    assert "quota" in data["notice"]
    assert "within 24 hours" in data["answer"]
    assert data["usage"] is None


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock)
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval(abstain=True))
def test_query_abstains_without_calling_the_llm(mock_retrieve, mock_generate, client):
    data = client.post("/api/query", json={"question": "How do I bake bread?"}).json()
    assert data["answer_mode"] == "abstained"
    assert "not answering" in data["answer"]
    assert data["grounding"] is None
    mock_generate.assert_not_awaited()


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval(sources=[]))
def test_query_returns_404_when_nothing_is_indexed(mock_retrieve, client):
    assert client.post("/api/query", json={"question": "anything"}).status_code == 404


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, return_value=LLMResult(GOOD_ANSWER))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_query_is_cached_and_cache_respects_top_k(mock_retrieve, mock_generate, client):
    body = {"question": "What are KYC requirements?", "top_k": 5}
    first = client.post("/api/query", json=body).json()
    second = client.post("/api/query", json=body).json()
    assert first["cached"] is False and second["cached"] is True
    assert mock_generate.await_count == 1
    client.post("/api/query", json={**body, "top_k": 8})
    assert mock_generate.await_count == 2


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, side_effect=LLMError("timeout", "slow"))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_fallback_answers_are_not_cached(mock_retrieve, mock_generate, client):
    body = {"question": "What are KYC requirements?"}
    client.post("/api/query", json=body)
    assert client.post("/api/query", json=body).json()["cached"] is False


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, return_value=LLMResult(GOOD_ANSWER))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock,
       return_value=_retrieval(trace={"mode": "hybrid", "candidates": []}))
def test_query_include_trace(mock_retrieve, mock_generate, client):
    data = client.post("/api/query", json={"question": "KYC?", "include_trace": True}).json()
    assert data["trace"]["mode"] == "hybrid"
    assert mock_retrieve.await_args.kwargs["with_trace"] is True


def test_query_503_while_ingesting(client):
    import backend.main as main

    main.ingestion_status["running"] = True
    assert client.post("/api/query", json={"question": "KYC?"}).status_code == 503


# --- /api/query/stream --------------------------------------------------------------

def _stream_of(*chunks, error=None):
    async def _gen(question, sources, jurisdiction, usage=None, system_prompt=None):
        for chunk in chunks:
            yield chunk
        if error:
            raise error
        if usage is not None:
            usage.update(input_tokens=800, output_tokens=90)

    return _gen


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_stream_emits_sources_tokens_then_done(mock_retrieve, client, monkeypatch):
    monkeypatch.setattr("backend.pipeline.generate_answer_stream", _stream_of(GOOD_ANSWER[:60], GOOD_ANSWER[60:]))
    events = _sse_events(client.post("/api/query/stream", json={"question": "What are KYC requirements?"}))
    assert [e["type"] for e in events] == ["sources", "token", "token", "done"]
    assert len(events[0]["sources"]) == 2
    done = events[-1]
    assert done["answer_mode"] == "generated"
    assert done["grounding"]["verified_claims"] == 3
    assert done["usage"]["output_tokens"] == 90
    assert "first_token_ms" in done["timings_ms"]


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_stream_llm_failure_before_any_text_becomes_extractive_answer(mock_retrieve, client, monkeypatch):
    """The 2.0 bug: a quota error ended the stream cleanly with an empty answer."""
    monkeypatch.setattr("backend.pipeline.generate_answer_stream", _stream_of(error=LLMError("rate_limit", "429")))
    events = _sse_events(client.post("/api/query/stream", json={"question": "STR deadline NFIU?"}))
    types = [e["type"] for e in events]
    assert types == ["sources", "notice", "token", "done"]
    assert events[1]["answer_mode"] == "extractive" and events[1]["kind"] == "rate_limit"
    assert "within 24 hours" in events[2]["token"]
    assert events[-1]["answer_mode"] == "extractive"


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_stream_llm_failure_mid_answer_emits_error_event(mock_retrieve, client, monkeypatch):
    monkeypatch.setattr("backend.pipeline.generate_answer_stream", _stream_of("Partial text", error=LLMError("unavailable", "503")))
    events = _sse_events(client.post("/api/query/stream", json={"question": "KYC?"}))
    assert [e["type"] for e in events] == ["sources", "token", "error"]
    assert events[-1]["kind"] == "unavailable"


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval(abstain=True))
def test_stream_abstains(mock_retrieve, client, monkeypatch):
    called = []
    monkeypatch.setattr("backend.pipeline.generate_answer_stream", lambda *a, **k: called.append(1))
    events = _sse_events(client.post("/api/query/stream", json={"question": "How do I bake bread?"}))
    assert [e["type"] for e in events] == ["sources", "notice", "token", "done"]
    assert events[-1]["answer_mode"] == "abstained"
    assert not called


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_stream_second_request_is_served_from_cache(mock_retrieve, client, monkeypatch):
    monkeypatch.setattr("backend.pipeline.generate_answer_stream", _stream_of(GOOD_ANSWER))
    body = {"question": "What are KYC requirements?"}
    client.post("/api/query/stream", json=body)
    events = _sse_events(client.post("/api/query/stream", json=body))
    assert events[-1]["cached"] is True
    assert "".join(e["token"] for e in events if e["type"] == "token") == GOOD_ANSWER
    assert mock_retrieve.await_count == 1


# --- /api/compare ---------------------------------------------------------------------

@patch("backend.main.generate_comparison", new_callable=AsyncMock,
       return_value=LLMResult("Financial institutions shall verify customer identity before opening an account [1].", 5, 5))
@patch("backend.main.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_compare_flattens_sources_in_citation_order(mock_retrieve, mock_compare, client):
    res = client.post("/api/compare", json={"topic": "KYC", "jurisdictions": ["nigeria", "ghana"]})
    assert res.status_code == 200
    data = res.json()
    assert data["sources_by_jurisdiction"] == {"nigeria": 2, "ghana": 2}
    assert len(data["sources"]) == 4
    assert data["grounding"]["verified_claims"] == 1
    assert mock_retrieve.await_count == 2


def test_compare_rejects_all_and_duplicates(client):
    assert client.post("/api/compare", json={"topic": "KYC", "jurisdictions": ["all", "ghana"]}).status_code == 422
    assert client.post("/api/compare", json={"topic": "KYC", "jurisdictions": ["ghana", "ghana"]}).status_code == 422


@patch("backend.main.generate_comparison", new_callable=AsyncMock, side_effect=LLMError("rate_limit", "429"))
@patch("backend.main.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_compare_reports_rate_limit_as_429(mock_retrieve, mock_compare, client):
    res = client.post("/api/compare", json={"topic": "KYC", "jurisdictions": ["nigeria", "ghana"]})
    assert res.status_code == 429
    assert "quota" in res.json()["detail"]


# --- health, corpus, admin, headers -------------------------------------------------

def test_health_ok(client):
    data = client.get("/health").json()
    assert data["status"] == "ok"
    assert data["documents_indexed"] == 40 and data["chunks_indexed"] == 7000
    assert data["pipeline"]["retrieval_mode"] == settings.retrieval_mode
    assert data["version"]


def test_health_degraded_when_vector_store_is_down(client, monkeypatch):
    def boom():
        raise ConnectionError("qdrant unreachable")

    monkeypatch.setattr("backend.main.get_corpus_stats", boom)
    data = client.get("/health").json()
    assert data["status"] == "degraded"
    assert data["chunks_indexed"] == 0


def test_health_degraded_when_ingestion_failed(client):
    import backend.main as main

    main.ingestion_status["error"] = "boom"
    data = client.get("/health").json()
    assert data["status"] == "degraded" and data["ingestion_error"] == "boom"


def test_documents_endpoint(client):
    data = client.get("/api/documents").json()
    assert data["documents"] == 40 and data["official_documents"] == 27


def test_ingest_is_disabled_without_an_admin_key(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_api_key", "")
    import backend.main as main

    assert client.post("/api/ingest").status_code == 403
    main.limiter.reset()
    assert client.post("/api/ingest", headers={"X-API-Key": "anything"}).status_code == 403


def test_ingest_requires_the_right_key(client, monkeypatch):
    import backend.main as main

    monkeypatch.setattr(settings, "admin_api_key", "s3cret")
    monkeypatch.setattr(main, "run_ingestion", AsyncMock(return_value={"status": "skipped"}))
    assert client.post("/api/ingest", headers={"X-API-Key": "wrong"}).status_code == 403
    main.limiter.reset()
    res = client.post("/api/ingest", headers={"X-API-Key": "s3cret"})
    assert res.status_code == 200 and res.json()["status"] == "started"


def test_security_headers_and_request_id(client):
    res = client.get("/")
    assert res.status_code == 200
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in res.headers["Content-Security-Policy"]
    assert res.headers["X-Request-ID"]
    assert client.get("/health", headers={"X-Request-ID": "abc123"}).headers["X-Request-ID"] == "abc123"


def test_client_ip_uses_forwarded_header_only_when_trusted(monkeypatch):
    from starlette.requests import Request

    from backend.main import client_ip

    scope = {"type": "http", "headers": [(b"x-forwarded-for", b"203.0.113.9, 10.0.0.1")], "client": ("127.0.0.1", 1)}
    monkeypatch.setattr(settings, "trust_proxy", False)
    assert client_ip(Request(scope)) == "127.0.0.1"
    monkeypatch.setattr(settings, "trust_proxy", True)
    assert client_ip(Request(scope)) == "203.0.113.9"


# --- protection for the public demo ---------------------------------------------

@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, return_value=LLMResult(GOOD_ANSWER))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_llm_endpoints_have_a_per_ip_limit(mock_retrieve, mock_generate, client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_llm", "2/day")
    codes = [client.post("/api/query", json={"question": f"KYC question {i}?"}).status_code for i in range(3)]
    assert codes == [200, 200, 429]
    # The limit is per address: another client IP is still served.
    monkeypatch.setattr(settings, "trust_proxy", True)
    res = client.post("/api/query", json={"question": "KYC question 9?"}, headers={"X-Forwarded-For": "203.0.113.7"})
    assert res.status_code == 200


def test_llm_endpoint_limits_combine_both_settings(monkeypatch):
    from backend.main import llm_endpoint_limits

    monkeypatch.setattr(settings, "rate_limit_query", "30/minute")
    monkeypatch.setattr(settings, "rate_limit_llm", "10/minute;100/day")
    assert llm_endpoint_limits() == "30/minute;10/minute;100/day"
    monkeypatch.setattr(settings, "rate_limit_llm", "")
    assert llm_endpoint_limits() == "30/minute"


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_daily_cap_turns_answers_extractive(mock_retrieve, client, monkeypatch):
    from backend.generation import llm_provider

    class _Inner:
        name = "fake-model"

        def generate_result(self, system_prompt, user_prompt):
            return LLMResult(GOOD_ANSWER, 10, 10)

    guarded = llm_provider.GuardedProvider(_Inner(), llm_provider.DailyCap(1), llm_provider.UsageMeter())
    monkeypatch.setattr(llm_provider, "_provider", guarded)
    first = client.post("/api/query", json={"question": "What are KYC requirements?"}).json()
    second = client.post("/api/query", json={"question": "What is the STR filing deadline?"}).json()
    assert first["answer_mode"] == "generated"
    assert second["answer_mode"] == "extractive"
    # A cached answer makes no LLM call, so it is still served after the cap.
    again = client.post("/api/query", json={"question": "What are KYC requirements?"}).json()
    assert again["cached"] is True and again["answer_mode"] == "generated"


@patch("backend.main.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_daily_cap_makes_compare_return_429(mock_retrieve, client, monkeypatch):
    from backend.generation import llm_provider

    guarded = llm_provider.GuardedProvider(object.__new__(type("X", (), {"name": "x"})), llm_provider.DailyCap(1))
    guarded.cap.acquire()  # the cap is already used up
    monkeypatch.setattr(llm_provider, "_provider", guarded)
    res = client.post("/api/compare", json={"topic": "STR deadlines", "jurisdictions": ["nigeria", "ghana"]})
    assert res.status_code == 429


# --- one pipeline ------------------------------------------------------------------------

@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, return_value=LLMResult(GOOD_ANSWER, 800, 90))
@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval())
def test_stream_and_rest_return_the_same_verified_answer(mock_retrieve, mock_generate, client, monkeypatch):
    """Both endpoints drain backend.pipeline.answer_events, so the answer a
    visitor streams is scored exactly like the one the evaluation measures."""
    monkeypatch.setattr("backend.pipeline.generate_answer_stream", _stream_of(GOOD_ANSWER[:60], GOOD_ANSWER[60:]))
    rest = client.post("/api/query", json={"question": "What are KYC requirements?", "include_trace": True}).json()
    events = _sse_events(client.post("/api/query/stream", json={"question": "What are KYC requirements?", "include_trace": True}))
    streamed, done = events[0], events[-1]

    assert "".join(e["token"] for e in events if e["type"] == "token") == rest["answer"]
    assert streamed["sources"] == rest["sources"]
    for field in ("category", "risk_level", "follow_up_questions"):
        assert streamed[field] == rest[field]
    for claim in done["grounding"]["claims"]:
        claim.pop("weight")  # internal to the score; the REST response model leaves it out
    for field in ("answer_mode", "grounding", "citations", "confidence", "usage", "notice"):
        assert done[field] == rest[field], field


@patch("backend.pipeline.aretrieve_full", new_callable=AsyncMock, return_value=_retrieval(sources=[]))
def test_stream_returns_404_when_nothing_is_indexed(mock_retrieve, client):
    assert client.post("/api/query/stream", json={"question": "KYC?", "jurisdiction": "kenya"}).status_code == 404
