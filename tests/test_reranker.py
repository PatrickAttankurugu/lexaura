"""Tests for the cross-encoder reranker's pure scoring/ordering logic.

These tests exercise the model-independent parts (score application, ordering,
truncation, edge cases) so they run fast without loading the cross-encoder.
"""

import math

from backend.retrieval.reranker import _sigmoid, apply_rerank_scores


def test_sigmoid_monotonic_and_bounded():
    assert _sigmoid(-10) < _sigmoid(0) < _sigmoid(10)
    assert 0.0 < _sigmoid(-10) < 0.01
    assert 0.99 < _sigmoid(10) < 1.0
    assert abs(_sigmoid(0) - 0.5) < 1e-9


def test_apply_rerank_scores_reorders_by_cross_encoder_score():
    candidates = [
        {"text": "a", "relevance_score": 0.9},
        {"text": "b", "relevance_score": 0.8},
        {"text": "c", "relevance_score": 0.7},
    ]
    # Cross-encoder logits: c is most relevant, a least.
    raw_scores = [-2.0, 1.0, 5.0]
    out = apply_rerank_scores(candidates, raw_scores, top_k=3)
    assert [c["text"] for c in out] == ["c", "b", "a"]


def test_apply_rerank_scores_adds_normalized_score_field():
    candidates = [{"text": "a", "relevance_score": 0.5}]
    out = apply_rerank_scores(candidates, [0.0], top_k=1)
    assert "rerank_score" in out[0]
    assert abs(out[0]["rerank_score"] - 0.5) < 1e-6


def test_apply_rerank_scores_truncates_to_top_k():
    candidates = [{"text": str(i), "relevance_score": 0.5} for i in range(10)]
    scores = [float(i) for i in range(10)]
    out = apply_rerank_scores(candidates, scores, top_k=3)
    assert len(out) == 3
    # Highest scores (9, 8, 7) survive.
    assert [c["text"] for c in out] == ["9", "8", "7"]


def test_apply_rerank_scores_empty():
    assert apply_rerank_scores([], [], top_k=5) == []


def test_apply_rerank_scores_preserves_original_metadata():
    candidates = [{"text": "x", "relevance_score": 0.5, "source_title": "Act 930", "country": "Ghana"}]
    out = apply_rerank_scores(candidates, [3.0], top_k=1)
    assert out[0]["source_title"] == "Act 930"
    assert out[0]["country"] == "Ghana"
    # Original dense+keyword score is retained alongside the new rerank score.
    assert out[0]["relevance_score"] == 0.5
