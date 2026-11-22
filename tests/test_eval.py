"""Tests for the evaluation harness's pure helpers and the golden set."""

import json
from pathlib import Path

from scripts.evaluate import (
    _fact_accuracy,
    _matches_any,
    _parse_judge_score,
    _passage_metrics,
    _retrieval_metrics,
    abstention_stats,
)


def test_matches_any_case_insensitive():
    assert _matches_any("CBN AML/CFT Regulations 2022", ["cbn"]) is True
    assert _matches_any("Bank of Ghana Guideline", ["FATF", "FIC"]) is False


def test_retrieval_metrics_hit_at_rank_1():
    sources = [{"source_title": "CBN CDD Regulations 2023"}, {"source_title": "FATF"}]
    assert _retrieval_metrics(sources, ["CBN"]) == (1.0, 1.0)


def test_retrieval_metrics_hit_at_rank_3():
    sources = [
        {"source_title": "Irrelevant A"},
        {"source_title": "Irrelevant B"},
        {"source_title": "NFIU Reporting Requirements"},
    ]
    hit, rr = _retrieval_metrics(sources, ["NFIU"])
    assert hit == 1.0 and abs(rr - 1 / 3) < 1e-6


def test_retrieval_metrics_miss():
    assert _retrieval_metrics([{"source_title": "Something else"}], ["CBN"]) == (0.0, 0.0)


def test_passage_hit_needs_the_fact_as_well_as_the_title():
    sources = [
        {"source_title": "CBN CDD Regulations", "text": "This part deals with record keeping."},
        {"source_title": "CBN CDD Regulations", "text": "The threshold is NGN 5,000,000."},
    ]
    # The right document at rank 1 is not enough: the fact is in the rank 2 passage.
    assert _retrieval_metrics(sources, ["CBN"]) == (1.0, 1.0)
    assert _passage_metrics(sources, ["CBN"], ["5000000"]) == (1.0, 0.5)
    assert _passage_metrics(sources, ["CBN"], ["beneficial owner"]) == (0.0, 0.0)


def test_fact_accuracy_partial():
    answer = "The threshold is NGN 5,000,000 and reports go to the NFIU."
    assert _fact_accuracy(answer, ["5,000,000", "NFIU", "BVN"]) == 2 / 3


def test_fact_accuracy_no_facts_is_perfect():
    assert _fact_accuracy("anything", []) == 1.0


def test_parse_judge_score():
    assert _parse_judge_score("SCORE: 5") == 1.0
    assert _parse_judge_score("score: 3") == 0.5
    assert _parse_judge_score("4") == 0.75
    # A digit inside prose is not a score (the 2.0 parser took the first digit it saw).
    assert _parse_judge_score("The answer cites 2 sources and is good.") is None


def test_abstention_stats_separates_scopes():
    stats = abstention_stats([0.9, 0.4, 0.01], [0.001, 0.03], threshold=0.02)
    assert stats["in_scope_answered"] == 2 and stats["in_scope_answer_rate"] == 0.667
    assert stats["out_of_scope_declined"] == 1 and stats["out_of_scope_decline_rate"] == 0.5
    assert stats["lowest_in_scope_score"] == 0.01
    assert stats["highest_out_of_scope_score"] == 0.03


def test_golden_set_is_valid():
    path = Path(__file__).resolve().parent.parent / "eval" / "golden_set.json"
    items = json.loads(path.read_text(encoding="utf-8"))["items"]
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)), "golden set ids must be unique"
    valid_j = {"all", "nigeria", "ghana", "kenya", "south_africa", "international"}
    in_scope = [i for i in items if i.get("expected_behavior") != "abstain"]
    out_of_scope = [i for i in items if i.get("expected_behavior") == "abstain"]
    assert len(in_scope) >= 25 and len(out_of_scope) >= 5
    for item in items:
        assert item["jurisdiction"] in valid_j
    for item in in_scope:
        assert item["expected_source_keywords"] and item["expected_facts"]
