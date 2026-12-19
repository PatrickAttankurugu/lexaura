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


# --- 4.0 harness: hard set, generation metrics, cost estimate --------------------

from scripts.evaluate import (  # noqa: E402
    _groups_hit,
    estimate_generation_cost,
    is_model_decline,
    render_markdown,
    summarize_generation,
)


def test_groups_hit_needs_every_instrument():
    sources = [{"source_title": "Anti-Money Laundering Act 2020 (Act 1044)"}, {"source_title": "FATF 40"}]
    assert _groups_hit(sources, [["Act 1044"], ["FATF 40"]]) == 1.0
    assert _groups_hit(sources, [["Act 1044"], ["Money Laundering (Prevention"]]) == 0.0
    assert _groups_hit(sources, None) is None


def test_model_decline_reads_the_direct_answer_only():
    declined = "**Direct Answer**\nThe passages provided do not address paid-up capital for VASPs in Kenya.\n**Key References**\n- none"
    assert is_model_decline(declined) is True
    answered = (
        "**Direct Answer**\nA report must be filed within 24 hours [1].\n"
        "**Compliance Implications**\nThe passages do not state the penalty [2]."
    )
    assert is_model_decline(answered) is False
    assert is_model_decline("I cannot answer this from the supplied text.") is True


def test_cost_estimate_counts_judge_calls():
    no_judge = estimate_generation_cost(10, 1500, 500, False, 100)
    assert no_judge["llm_calls"] == 10 and no_judge["input_tokens"] == 15000 and no_judge["output_tokens"] == 5000
    # gemini-2.5-flash: 15k * 0.30/M + 5k * 2.50/M
    assert abs(no_judge["usd_by_model"]["gemini-2.5-flash"] - (0.0045 + 0.0125)) < 1e-6
    with_judge = estimate_generation_cost(10, 1500, 500, True, 100)
    assert with_judge["llm_calls"] == 20 and with_judge["input_tokens"] == 15000 + 10 * 600


def test_summarize_generation_metrics():
    answers = [
        {"outcome": "answered", "subset": "core", "groundedness": 1.0, "total_claims": 4, "supported_claims": 4,
         "citation_precision": 1.0, "citation_coverage": 1.0, "fact_accuracy": 0.5, "invalid_citations": 0, "latency_ms": 100},
        {"outcome": "answered", "subset": "hard", "groundedness": 0.5, "total_claims": 4, "supported_claims": 2,
         "citation_precision": 0.5, "citation_coverage": 1.0, "fact_accuracy": 1.0, "invalid_citations": 1, "latency_ms": 300},
        {"outcome": "model", "subset": "hard", "latency_ms": 50},
    ]
    declines = [{"outcome": "gate"}, {"outcome": "model"}, {"outcome": "answered"}, {"outcome": "gate"}]
    s = summarize_generation(answers, declines)
    assert s["answered"] == 2 and s["groundedness"] == 0.75 and s["supported_claim_share"] == 0.75
    assert s["answers_with_invalid_citation"] == 1 and s["wrongly_declined"] == 1
    assert s["declined_by_gate"] == 2 and s["declined_by_model"] == 1 and s["abstention_rate"] == 0.75
    assert s["by_subset"]["hard"]["questions"] == 1


def test_scorecard_says_generation_not_run_with_cost():
    ablation = [{"name": "Hybrid + rerank", "hit_at_1": 1.0, "hit_at_k": 1.0, "passage_hit_at_k": 1.0, "mrr": 1.0,
                 "official_share": 1.0, "mean_latency_ms": 5, "all_groups_hit_at_k": None}]
    card = {
        "generated_at": "2026-12-16T00:00:00", "golden_set_version": "4.0",
        "corpus": {"documents": 1, "official_documents": 1, "synthetic_documents": 0, "chunks": 1},
        "config": {"embedding_model": "e", "reranker_model": "r"},
        "retrieval": {"num_questions": 1, "top_k": 5, "production_config": "Hybrid + rerank", "ablation": ablation, "note": ""},
        "abstention": {"threshold": 0.3, "in_scope_questions": 1, "in_scope_answered": 1, "in_scope_answer_rate": 1.0,
                       "out_of_scope_questions": 1, "out_of_scope_declined": 1, "out_of_scope_decline_rate": 1.0,
                       "lowest_in_scope_score": 0.9, "highest_out_of_scope_score": 0.01, "note": ""},
        "generation": None,
        "generation_cost_estimate": {
            "basis": "b.", "prices_note": "p.", "usd_by_model_order": ["gemini-2.5-flash"],
            "without_judge": estimate_generation_cost(2, 1000, 500, False, 100),
            "with_judge": estimate_generation_cost(2, 1000, 500, True, 100),
        },
    }
    md = render_markdown(card)
    assert "Not run yet: needs an LLM" in md and "gemini-2.5-flash" in md


def test_hard_items_are_documented():
    path = Path(__file__).resolve().parent.parent / "eval" / "golden_set.json"
    items = json.loads(path.read_text(encoding="utf-8"))["items"]
    hard = [i for i in items if i.get("difficulty") == "hard"]
    assert len(hard) >= 20
    types = {i["type"] for i in hard}
    assert {"multi_hop", "negation", "paraphrase", "unanswerable_in_domain"} <= types
    for item in hard:
        assert item["authoring_note"]
        if item["type"] == "multi_hop":
            assert len(item["expected_source_groups"]) >= 2
        if item["type"] == "unanswerable_in_domain":
            assert item["expected_behavior"] == "abstain"


def test_generation_checkpoint_skips_finished_questions(tmp_path, monkeypatch):
    import scripts.evaluate as ev
    from backend.generation import llm_provider

    calls = []

    async def fake_answer(question, jurisdiction, top_k, **kwargs):
        calls.append(question)
        llm_provider.USAGE.record(100, 10)
        return {"answer_mode": "abstained", "answer": "Not answering.", "processing_time_ms": 1}

    monkeypatch.setattr("backend.pipeline.answer_question", fake_answer)
    items = [
        {"id": "a1", "question": "Q1?", "expected_behavior": "abstain"},
        {"id": "a2", "question": "Q2?", "expected_behavior": "abstain"},
    ]
    path = tmp_path / "ckpt.jsonl"
    first = ev.evaluate_generation(items[:1], use_judge=False, delay=0, limit=None, checkpoint=path)
    assert first["num_questions"] == 1 and first["usage"]["calls"] == 1
    second = ev.evaluate_generation(items, use_judge=False, delay=0, limit=None, checkpoint=path)
    assert calls == ["Q1?", "Q2?"], "the finished question is not asked again"
    assert second["num_questions"] == 2
    assert second["usage"]["calls"] == 2 and second["usage"]["input_tokens"] == 200


def test_usd_for_known_and_unknown_models():
    from scripts.evaluate import usd_for

    assert usd_for("claude-sonnet-5-5", 1_000_000, 100_000) == 3.0
    assert usd_for("ollama/qwen", 10, 10) == 0.0
    assert usd_for("unknown-model", 10, 10) is None


# --- measurement fixes: whitespace, intervals, saved answers ---------------------------

def test_fact_matching_ignores_line_breaks_inside_a_fact():
    """PDF text breaks lines mid-sentence. Before this was normalised, a fact
    split across a break could never match, so one hard question had no
    reachable gold passage."""
    from scripts.evaluate import _contains_fact, _fact_accuracy

    passage = "Simplified CDD measures shall be forwarded to the\nCBN  for approval before implementation."
    assert _contains_fact(passage, ["forwarded to the CBN for approval"])
    assert _fact_accuracy(passage, ["forwarded to the CBN for approval", "5,000,000"]) == 0.5


def test_wilson_interval_is_wide_on_a_small_set_and_sane_at_the_edges():
    from scripts.evaluate import wilson_interval

    low, high = wilson_interval(6, 16)
    assert low < 0.375 < high and high - low > 0.4      # 16 questions say little
    low, high = wilson_interval(30, 30)
    assert high == 1.0 and 0.85 < low < 1.0             # 30 of 30 is not "100%, certain"
    assert wilson_interval(0, 16)[0] == 0.0
    assert wilson_interval(0, 0) is None


def test_a_saved_run_can_be_rescored_without_the_llm(tmp_path, sources):
    """--save-answers keeps the answer and its passages; --rescore runs today's
    claim check over them and rebuilds the generation metrics."""
    from scripts.evaluate import _answer_record, rescore_generation

    item = {"id": "q1", "question": "When must an STR be filed?", "jurisdiction": "nigeria",
            "expected_facts": ["24 hours"], "expected_source_keywords": ["NFIU"]}
    declined = {"id": "q2", "question": "How do I bake bread?", "expected_behavior": "abstain"}
    api_sources = [
        {"title": s["source_title"], "country": s["country"], "year": s["year"], "page": s["page"],
         "section": s["section"], "provenance": s["provenance"], "relevance_score": s["relevance_score"],
         "full_text": s["text"]}
        for s in sources
    ]
    answered = {
        "answer_mode": "generated", "sources": api_sources, "processing_time_ms": 900,
        "usage": {"output_tokens": 40},
        "answer": "**Direct Answer**\nA suspicious transaction report shall be filed with the NFIU within 24 hours [2].",
    }
    gate = {"answer_mode": "abstained", "answer": "**Direct Answer**\nNot answering.", "sources": api_sources}
    path = tmp_path / "answers.jsonl"
    with path.open("w", encoding="utf-8") as f:
        f.write(json.dumps(_answer_record(item, "answer", answered, 0.75)) + "\n")
        f.write(json.dumps(_answer_record(declined, "abstain", gate, None)) + "\n")

    generation = rescore_generation(path, [item, declined], {"model": "claude-sonnet-5-5", "usage": {"usd": 0.5}})

    assert generation["model"] == "claude-sonnet-5-5" and generation["usage"] == {"usd": 0.5}   # run details kept
    assert generation["rescored_from"] == "answers.jsonl"
    assert generation["answered"] == 1 and generation["fact_accuracy"] == 1.0
    assert generation["groundedness"] == 1.0 and generation["citation_precision"] == 1.0
    assert generation["judge_quality"] == 0.75                                                  # the recorded rating
    assert generation["declined_by_gate"] == 1 and generation["abstention_rate"] == 1.0
