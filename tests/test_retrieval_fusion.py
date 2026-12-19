"""Tests for rank fusion, the retrieval pipeline wiring and the abstention gate.

The dense retriever, the BM25 index and the cross-encoder are replaced with
fakes, so these run without Qdrant or any model.
"""

import pytest

from backend.config import settings
from backend.retrieval import retriever
from backend.retrieval.bm25 import BM25Index
from backend.retrieval.retriever import retrieve_full, rrf_fuse


def test_rrf_rewards_agreement_between_lists():
    scores = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]], k=60)
    # "a" and "b" appear in both lists and must outrank the single-list documents.
    assert min(scores["a"], scores["b"]) > max(scores["c"], scores["d"])
    assert scores["a"] == pytest.approx(1 / 61 + 1 / 62)


def test_rrf_single_list_keeps_order():
    scores = rrf_fuse([["x", "y", "z"]], k=60)
    assert scores["x"] > scores["y"] > scores["z"]


def test_rrf_empty():
    assert rrf_fuse([], k=60) == {}
    assert rrf_fuse([[]], k=60) == {}


DOCS = [
    {"id": "d1", "source_title": "CBN CDD Regulations", "country": "Nigeria", "year": 2023,
     "regulatory_body": "CBN", "text": "Banks shall verify the identity of every customer before opening an account."},
    {"id": "d2", "source_title": "POCAMLA", "country": "Kenya", "year": 2009,
     "regulatory_body": "Parliament", "text": "A reporting institution under POCAMLA shall report suspicious activity."},
    {"id": "d3", "source_title": "FATF Recommendations", "country": "International", "year": 2025,
     "regulatory_body": "FATF", "text": "Countries should require financial institutions to undertake customer due diligence."},
]


@pytest.fixture
def fake_stack(monkeypatch):
    """Dense returns d1 then d3; BM25 is a real index over DOCS; rerank is controllable."""
    monkeypatch.setattr(
        retriever, "_dense_search",
        lambda question, country, limit, official_only=False: [
            (d, d["id"], score) for d, score in ((DOCS[0], 0.8), (DOCS[2], 0.6))
            if not country or d["country"] == country
        ],
    )
    monkeypatch.setattr(retriever, "get_bm25_index", lambda: BM25Index(DOCS))
    rerank_scores: dict[str, float] = {}

    def fake_rerank(question, candidates, top_k):
        out = [dict(c, rerank_score=rerank_scores.get(c["id"], 0.5)) for c in candidates]
        out.sort(key=lambda c: c["rerank_score"], reverse=True)
        return out[:top_k]

    import backend.retrieval.reranker as reranker_module

    monkeypatch.setattr(reranker_module, "rerank", fake_rerank)
    return rerank_scores


def test_bm25_recalls_what_dense_missed(fake_stack):
    # The dense fake never returns d2; only the lexical path can find "POCAMLA".
    result = retrieve_full("What does POCAMLA require?", "all", top_k=3, mode="hybrid", rerank=False)
    ids = [s["id"] for s in result.sources]
    assert "d2" in ids
    d2 = next(s for s in result.sources if s["id"] == "d2")
    assert d2["dense_rank"] is None and d2["bm25_rank"] == 1


def test_dense_only_mode_skips_bm25(fake_stack):
    result = retrieve_full("What does POCAMLA require?", "all", top_k=3, mode="dense", rerank=False)
    assert [s["id"] for s in result.sources] == ["d1", "d3"]
    assert all(s["bm25_rank"] is None for s in result.sources)


def test_rerank_score_becomes_the_displayed_relevance(fake_stack):
    fake_stack.update({"d3": 0.95, "d1": 0.40, "d2": 0.10})
    result = retrieve_full("customer due diligence", "all", top_k=3, mode="hybrid", rerank=True)
    assert result.sources[0]["id"] == "d3"
    assert result.sources[0]["relevance_score"] == 0.95
    assert result.top_score == 0.95
    assert not result.abstain


def test_abstains_when_best_passage_is_irrelevant(fake_stack, monkeypatch):
    monkeypatch.setattr(settings, "abstain_threshold", 0.05)
    fake_stack.update({"d1": 0.001, "d2": 0.002, "d3": 0.003})
    result = retrieve_full("How do I bake bread?", "all", top_k=3, mode="hybrid", rerank=True)
    assert result.abstain
    assert result.top_score == 0.003


def test_no_abstention_without_rerank(fake_stack, monkeypatch):
    monkeypatch.setattr(settings, "abstain_threshold", 0.99)
    result = retrieve_full("customer due diligence", "all", top_k=3, mode="hybrid", rerank=False)
    assert not result.abstain
    assert result.top_score is None


def test_jurisdiction_filter_applies_to_both_retrievers(fake_stack):
    result = retrieve_full("customer identity POCAMLA", "kenya", top_k=3, mode="hybrid", rerank=False)
    assert {s["country"] for s in result.sources} == {"Kenya"}


def test_trace_reports_both_stages(fake_stack):
    result = retrieve_full("KYC identity rules", "all", top_k=2, mode="hybrid", rerank=True, with_trace=True)
    trace = result.trace
    assert trace["mode"] == "hybrid" and trace["rerank"] is True
    assert trace["dense_candidates"] == 2
    assert trace["bm25_candidates"] >= 1
    assert "know" in trace["expansion_terms"]  # from "know your customer"
    assert sum(1 for row in trace["candidates"] if row["selected"]) == len(result.sources)


def test_unknown_mode_is_rejected(fake_stack):
    with pytest.raises(ValueError):
        retrieve_full("q", "all", top_k=3, mode="magic")


def test_official_only_keeps_synthetic_summaries_out_of_bm25():
    docs = [
        {"id": "o1", "source_title": "Act", "country": "Ghana", "provenance": "official_document",
         "text": "A suspicious transaction report shall be filed within twenty-four hours."},
        {"id": "s1", "source_title": "Summary", "country": "Ghana", "provenance": "synthetic_fallback",
         "text": "Suspicious transaction report filing: twenty-four hours after suspicion."},
    ]
    index = BM25Index(docs)
    assert {d["id"] for d, _ in index.search("suspicious transaction report")} == {"o1", "s1"}
    assert [d["id"] for d, _ in index.search("suspicious transaction report", official_only=True)] == ["o1"]


def test_corpus_index_follows_the_setting_unless_told_otherwise(monkeypatch):
    monkeypatch.setattr(settings, "include_synthetic", True)
    assert retriever.CorpusIndex().official_only is False
    assert retriever.CorpusIndex(include_synthetic=False).official_only is True
    monkeypatch.setattr(settings, "include_synthetic", False)
    assert retriever.CorpusIndex().official_only is True
    assert retriever.CorpusIndex(include_synthetic=True).official_only is False
