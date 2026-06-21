"""Tests for the evaluation harness pure helpers and the scorecard endpoint."""

import json

from scripts.evaluate import _fact_accuracy, _matches_any, _retrieval_metrics


def test_matches_any_case_insensitive():
    assert _matches_any("CBN AML/CFT Regulations 2022", ["cbn"]) is True
    assert _matches_any("Bank of Ghana Guideline", ["FATF", "FIC"]) is False


def test_retrieval_metrics_hit_at_rank_1():
    sources = [{"source_title": "CBN CDD Regulations 2023"}, {"source_title": "FATF"}]
    recall, rr = _retrieval_metrics(sources, ["CBN"])
    assert recall == 1.0
    assert rr == 1.0


def test_retrieval_metrics_hit_at_rank_3():
    sources = [
        {"source_title": "Irrelevant A"},
        {"source_title": "Irrelevant B"},
        {"source_title": "NFIU Reporting Requirements"},
    ]
    recall, rr = _retrieval_metrics(sources, ["NFIU"])
    assert recall == 1.0
    assert abs(rr - (1 / 3)) < 1e-6


def test_retrieval_metrics_miss():
    sources = [{"source_title": "Something else"}]
    recall, rr = _retrieval_metrics(sources, ["CBN"])
    assert recall == 0.0
    assert rr == 0.0


def test_fact_accuracy_partial():
    answer = "The threshold is NGN 5,000,000 and reports go to the NFIU."
    assert _fact_accuracy(answer, ["5,000,000", "NFIU", "BVN"]) == 2 / 3


def test_fact_accuracy_no_facts_is_perfect():
    assert _fact_accuracy("anything", []) == 1.0


def test_golden_set_is_valid_and_aligned():
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "eval" / "golden_set.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data["items"]
    assert len(items) >= 25
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)), "golden set ids must be unique"
    valid_j = {"all", "nigeria", "ghana", "kenya", "south_africa", "international"}
    for i in items:
        assert i["jurisdiction"] in valid_j
        assert i["expected_source_keywords"]
        assert i["expected_facts"]
