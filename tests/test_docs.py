"""The README must not drift from the scorecard.

Every headline figure the README states is read here from ``eval/scorecard.json``
and looked up in the text. Re-running the evaluation without updating the
README (or the reverse) fails CI.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
CARD = json.loads((ROOT / "eval" / "scorecard.json").read_text(encoding="utf-8"))


def _pct(value: float) -> str:
    return f"{value:.1%}"


def _row(section: str, name: str) -> dict:
    return next(a for a in CARD[section]["ablation"] if a["name"] == name)


def test_readme_ablation_table_matches_the_scorecard():
    for core in CARD["retrieval"]["ablation"]:
        hard = _row("retrieval_hard", core["name"])
        label = f"**{core['name']}**" if core["name"] == CARD["retrieval"]["production_config"] else core["name"]
        line = (
            f"| {label} | {_pct(core['passage_hit_at_k'])} | {core['mrr']:.3f} | "
            f"{_pct(hard['passage_hit_at_k'])} | {hard['mrr']:.3f} | {_pct(hard['all_groups_hit_at_k'])} |"
        )
        assert line in README, f"README ablation row is stale or missing: {line}"


def test_readme_headline_rows_carry_the_measured_rate_and_interval():
    def cell(row: dict) -> str:
        low, high = row["passage_hit_ci95"]
        return f"{_pct(row['passage_hit_at_k'])} ({low:.0%} to {high:.0%})"

    assert f"core set | {cell(_row('retrieval', 'Hybrid + rerank'))} |" in README
    assert f"excluded | {cell(_row('retrieval', 'Hybrid + rerank, official text only'))} |" in README
    assert f"hard set | {cell(_row('retrieval_hard', CARD['retrieval_hard']['production_config']))} |" in README


def test_readme_generation_figures_match_the_scorecard():
    g = CARD["generation"]
    core, hard = g["by_subset"]["core"], g["by_subset"]["hard"]
    for line in (
        f"| Groundedness | {_pct(g['groundedness'])} | {_pct(core['groundedness'])} | {_pct(hard['groundedness'])} |",
        f"| Citation precision | {_pct(g['citation_precision'])} | {_pct(core['citation_precision'])} | {_pct(hard['citation_precision'])} |",
        f"| Expected facts present in the answer | {_pct(g['fact_accuracy'])} | {_pct(core['fact_accuracy'])} | {_pct(hard['fact_accuracy'])} |",
        f"| Claims fully supported | {_pct(g['supported_claim_share'])} |",
        f"| Claims carrying a citation | {_pct(g['citation_coverage'])} |",
        f"| Answers citing a passage number that does not exist | {g['answers_with_invalid_citation']} of {g['answered']} |",
        f"| Questions that should be declined, declined | {g['declined_by_gate'] + g['declined_by_model']} of {g['should_abstain_questions']} |",
        f"| Answerable questions wrongly declined | {g['wrongly_declined']} of {g['answerable_questions']} |",
        f"`{g['model']}`",
        f"USD {g['usage']['usd']:.2f}, {g['usage']['calls']} calls",
    ):
        assert line in README, f"README generation figure is stale or missing: {line}"


def test_readme_corpus_and_test_counts_are_current():
    c = CARD["corpus"]
    assert f"{c['documents']} documents ({c['official_documents']} official instruments, {c['synthetic_documents']} hand-written" in README
    assert f"{c['chunks']:,} passages" in README


def test_no_em_dashes_in_the_docs():
    for path in ("README.md", "CLAUDE.md", "deploy/README.md", "eval/SCORECARD.md"):
        assert "\u2014" not in (ROOT / path).read_text(encoding="utf-8"), path


def test_readme_abstention_table_matches_the_scorecard():
    a = CARD["abstention"]
    dom = a["in_domain_unanswerable"]
    for line in (
        f"| Core, answerable (should pass) | {a['in_scope_questions']} | {a['in_scope_answered']} | {_pct(a['in_scope_answer_rate'])} |",
        f"| Out of scope (should decline) | {a['out_of_scope_questions']} | {a['out_of_scope_declined']} | {_pct(a['out_of_scope_decline_rate'])} |",
        f"| {dom['questions']} | {dom['declined_by_gate']} declined at the gate |",
    ):
        assert line in README, f"README abstention row is stale or missing: {line}"
    assert re.search(rf"\({a['threshold']} on the best reranked passage\)", README)
