"""LEXAURA evaluation harness.

Written to ``eval/scorecard.json`` (served by ``/api/eval/scorecard``) and
``eval/SCORECARD.md``. The golden set has two parts: the 3.0 **core** set (30
answerable and 8 out-of-scope questions, unchanged so numbers stay comparable)
and the 4.0 **hard** set (multi-hop, negation, paraphrase, and in-domain
questions the corpus cannot answer).

1. **Retrieval ablation** (no LLM). Every answerable question runs through five
   retriever configurations (dense, BM25, hybrid, dense + rerank, hybrid +
   rerank), reported separately for the core and hard sets:

   * document hit@k: an expected instrument is among the top k passages
   * passage hit@k: a top-k passage is from an expected instrument AND contains
     an expected fact (a stricter test than the title alone)
   * all-groups hit@k (multi-hop only): every required instrument is in the top k
   * MRR over the first passage hit, share of official text, mean latency

2. **Abstention at the gate** (no LLM). The relevance gate on the best reranked
   passage must decline out-of-scope questions and must not decline answerable
   ones. In-domain unanswerable questions are reported separately: they are
   expected to pass the gate, which leaves abstaining to the generator.

3. **Generation** (needs an LLM). Through the same pipeline the API uses:

   * faithfulness: groundedness from the claim check (semantic support plus
     the figure check), and the share of claims supported
   * answer correctness: expected facts present in the answer, and an optional
     LLM-judge rating
   * citation accuracy: citation precision (the cited passage supports the
     claim), citation coverage, and answers citing a passage that does not exist
   * abstention: of the questions that should be declined, the share declined
     by the gate or by the model; of answerable questions, the share wrongly
     declined

Sections 1 and 2 are deterministic and free, so they cover the full golden set
on every run. Section 3 costs LLM calls; ``--estimate-cost`` prints what a run
would cost without making any.

    python scripts/evaluate.py --retrieval-only        # sections 1 and 2
    python scripts/evaluate.py --estimate-cost         # 1 and 2, plus a cost estimate for 3
    python scripts/evaluate.py --no-judge              # everything except the judge
    python scripts/evaluate.py --max-usd 3             # stop the generation run past USD 3 of estimated spend
    python scripts/evaluate.py --save-answers eval/runs/answers.jsonl   # keep every answer and its passages
    python scripts/evaluate.py --rescore eval/runs/answers.jsonl        # re-score them later, no LLM calls
    LLM_PROVIDER=ollama python scripts/evaluate.py --no-judge   # free, with a local model
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from backend.config import settings  # noqa: E402
from backend.generation.llm_provider import active_model_name  # noqa: E402
from backend.utils.logger import get_logger, setup_logging  # noqa: E402

logger = get_logger("evaluate")

GOLDEN_PATH = _ROOT / "eval" / "golden_set.json"
SCORECARD_JSON = _ROOT / "eval" / "scorecard.json"
SCORECARD_MD = _ROOT / "eval" / "SCORECARD.md"

# (name, retrieval mode, rerank, include the synthetic summaries).
ABLATION_CONFIGS: list[tuple[str, str, bool, bool]] = [
    ("Dense only", "dense", False, True),
    ("BM25 only", "bm25", False, True),
    ("Hybrid (RRF)", "hybrid", False, True),
    ("Dense + rerank", "dense", True, True),
    ("Hybrid + rerank", "hybrid", True, True),
    ("Hybrid + rerank, official text only", "hybrid", True, False),
]


def production_config() -> str:
    """The row that matches what the server runs (``INCLUDE_SYNTHETIC`` decides which)."""
    return "Hybrid + rerank" if settings.include_synthetic else "Hybrid + rerank, official text only"


# --- Pure helpers (unit tested) -------------------------------------------------

def _matches_any(title: str, keywords: list[str]) -> bool:
    t = title.lower()
    return any(kw.lower() in t for kw in keywords)


def _normalize(text: str) -> str:
    """Lowercase, strip thousands separators and collapse whitespace.

    '5,000,000' matches '5000000', and a fact still matches when the PDF text
    breaks a line in the middle of it ("forwarded to the\nCBN for approval").
    """
    return " ".join(text.lower().replace(",", "").split())


def _contains_fact(text: str, facts: list[str]) -> bool:
    normalized = _normalize(text)
    return any(_normalize(f) in normalized for f in facts)


def _retrieval_metrics(sources: list[dict], expected_keywords: list[str]) -> tuple[float, float]:
    """(document hit, reciprocal rank of the first matching document)."""
    for rank, src in enumerate(sources, start=1):
        if _matches_any(src.get("source_title", ""), expected_keywords):
            return 1.0, 1.0 / rank
    return 0.0, 0.0


def _passage_metrics(
    sources: list[dict], expected_keywords: list[str], expected_facts: list[str]
) -> tuple[float, float]:
    """(passage hit, reciprocal rank): right instrument AND an expected fact in the text."""
    for rank, src in enumerate(sources, start=1):
        if _matches_any(src.get("source_title", ""), expected_keywords) and _contains_fact(
            src.get("text", ""), expected_facts
        ):
            return 1.0, 1.0 / rank
    return 0.0, 0.0


def _fact_accuracy(answer: str, facts: list[str]) -> float:
    if not facts:
        return 1.0
    a = _normalize(answer)
    return sum(1 for f in facts if _normalize(f) in a) / len(facts)


def _parse_judge_score(raw: str) -> float | None:
    """Read 'SCORE: n' (or a bare 1-5) and normalise it to 0-1."""
    match = re.search(r"SCORE:\s*([1-5])\b", raw, re.IGNORECASE) or re.fullmatch(r"\s*([1-5])\s*", raw)
    if not match:
        return None
    return (int(match.group(1)) - 1) / 4.0


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


def wilson_interval(successes: float, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval for a rate measured on ``n`` questions.

    The golden set is small, so a rate without its interval overstates what
    was learned. Wilson stays inside 0 to 1 and behaves at 0% and 100%, where
    the usual normal approximation collapses to a zero-width interval.
    """
    if n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)


def _is_out_of_scope(item: dict) -> bool:
    return item.get("expected_behavior") == "abstain"


def _is_hard(item: dict) -> bool:
    return item.get("difficulty") == "hard"


def _is_in_domain_unanswerable(item: dict) -> bool:
    return item.get("type") == "unanswerable_in_domain"


def _groups_hit(sources: list[dict], groups: list[list[str]] | None) -> float | None:
    """Multi-hop: 1.0 when every required instrument group has a passage in ``sources``."""
    if not groups:
        return None
    titles = [s.get("source_title", "") for s in sources]
    return 1.0 if all(any(_matches_any(t, g) for t in titles) for g in groups) else 0.0


# Sentences that decline. Matched on the Direct Answer section only, so a stated
# gap further down a real answer does not count as a refusal.
_DECLINE_RE = re.compile(
    r"(passages?|context|sources?|excerpts?|documents?) (provided |supplied |above |given )?"
    r"(do|does|did) not (contain|address|cover|state|specify|mention|include|provide|say|answer|give)"
    r"|\bnot (addressed|covered|stated|specified|provided|mentioned|included|found) in the "
    r"(passages?|context|sources?|excerpts?|documents?)"
    r"|\b(no|none of the) (passages?|information|sources?)\b.{0,60}\b(address|cover|answer|mention|state)"
    r"|\bcannot (be )?answer",
    re.IGNORECASE,
)


def is_model_decline(answer: str) -> bool:
    """True when the generated answer declines in its first sentences.

    A heuristic: it reads the first two sentences of the Direct Answer section
    (or of the answer, when the headings are missing) for a refusal. The
    scorecard says so wherever it reports a model decline.
    """
    text = answer or ""
    match = re.search(r"\*\*Direct Answer\*\*(.*?)(\n\s*\*\*|\Z)", text, re.DOTALL | re.IGNORECASE)
    head = match.group(1) if match else text[:400]
    first = " ".join(re.split(r"(?<=[.!?])\s+", head.strip())[:2])
    return bool(_DECLINE_RE.search(first))


def abstention_stats(in_scope_scores: list[float], out_scope_scores: list[float], threshold: float) -> dict:
    """How well a relevance threshold separates answerable from unanswerable questions."""
    answered = sum(1 for s in in_scope_scores if s >= threshold)
    declined = sum(1 for s in out_scope_scores if s < threshold)
    return {
        "threshold": threshold,
        "in_scope_questions": len(in_scope_scores),
        "in_scope_answered": answered,
        "in_scope_answer_rate": round(answered / len(in_scope_scores), 3) if in_scope_scores else None,
        "out_of_scope_questions": len(out_scope_scores),
        "out_of_scope_declined": declined,
        "out_of_scope_decline_rate": round(declined / len(out_scope_scores), 3) if out_scope_scores else None,
        "lowest_in_scope_score": round(min(in_scope_scores), 4) if in_scope_scores else None,
        "highest_out_of_scope_score": round(max(out_scope_scores), 4) if out_scope_scores else None,
    }


# List prices in USD per million tokens (input, output): Anthropic's published
# API prices for Claude (as of November 2026) and Google's paid-tier prices for
# Gemini (2025). Check the current price pages before relying on them.
PRICES_USD_PER_M = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
}


def usd_for(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Cost at list price, or None for a model without a known price (a local model costs nothing)."""
    if model.startswith("ollama/"):
        return 0.0
    price = PRICES_USD_PER_M.get(model)
    if price is None:
        return None
    return round(input_tokens / 1e6 * price[0] + output_tokens / 1e6 * price[1], 4)


def estimate_generation_cost(
    llm_calls: int, input_tokens: float, output_tokens: float, judge: bool, judge_prompt_tokens: float
) -> dict:
    """What a generation run would cost, per model, from per-call token counts.

    ``llm_calls`` counts questions the gate lets through (a declined question
    makes no LLM call). With the judge on, each answer adds one judge call
    whose input is the judge prompt plus the answer.
    """
    total_in = llm_calls * input_tokens
    total_out = llm_calls * output_tokens
    calls = llm_calls
    if judge:
        total_in += llm_calls * (judge_prompt_tokens + output_tokens)
        total_out += llm_calls * 8
        calls *= 2
    per_model = {
        model: round(total_in / 1e6 * p_in + total_out / 1e6 * p_out, 4)
        for model, (p_in, p_out) in PRICES_USD_PER_M.items()
    }
    return {
        "llm_calls": calls,
        "input_tokens": int(total_in),
        "output_tokens": int(total_out),
        "usd_by_model": per_model,
    }


# --- Section 1 and 2: retrieval (no LLM) ---------------------------------------

def _run_ablation(items: list[dict]) -> tuple[list[dict], list[dict], dict]:
    """Every configuration over ``items``. Returns (ablation rows, production per-item rows, sources by id)."""
    from backend.retrieval.retriever import CorpusIndex, retrieve_full

    ablation = []
    per_item: list[dict] = []
    production_sources: dict[str, list[dict]] = {}
    production = production_config()
    for name, mode, rerank, include_synthetic in ABLATION_CONFIGS:
        rows = []
        index = CorpusIndex(include_synthetic=include_synthetic)
        for item in items:
            t0 = time.perf_counter()
            result = retrieve_full(
                item["question"], item.get("jurisdiction", "all"), settings.top_k,
                mode=mode, rerank=rerank, index=index,
            )
            latency_ms = (time.perf_counter() - t0) * 1000
            sources = result.sources
            doc_hit, doc_rr = _retrieval_metrics(sources, item["expected_source_keywords"])
            passage_hit, passage_rr = _passage_metrics(
                sources, item["expected_source_keywords"], item.get("expected_facts", [])
            )
            rows.append(
                {
                    "id": item["id"],
                    "type": item.get("type", "core"),
                    "jurisdiction": item.get("jurisdiction", "all"),
                    "doc_hit": doc_hit,
                    "hit_at_1": 1.0 if doc_rr == 1.0 else 0.0,
                    "doc_rr": round(doc_rr, 3),
                    "passage_hit": passage_hit,
                    "passage_rr": round(passage_rr, 3),
                    "groups_hit": _groups_hit(sources, item.get("expected_source_groups")),
                    "official_share": (
                        sum(1 for s in sources if s.get("provenance") == "official_document") / len(sources)
                        if sources else 0.0
                    ),
                    "top_score": result.top_score,
                    "latency_ms": latency_ms,
                }
            )
            if name == production:
                production_sources[item["id"]] = [] if result.abstain else sources
        groups = [r["groups_hit"] for r in rows if r["groups_hit"] is not None]
        ablation.append(
            {
                "name": name,
                "mode": mode,
                "rerank": rerank,
                "include_synthetic": include_synthetic,
                "hit_at_1": _mean([r["hit_at_1"] for r in rows]),
                "hit_at_k": _mean([r["doc_hit"] for r in rows]),
                "passage_hit_at_k": _mean([r["passage_hit"] for r in rows]),
                "passage_hit_ci95": wilson_interval(sum(r["passage_hit"] for r in rows), len(rows)),
                "all_groups_hit_at_k": _mean(groups) if groups else None,
                "mrr": _mean([r["passage_rr"] for r in rows]),
                "official_share": _mean([r["official_share"] for r in rows]),
                "mean_latency_ms": round(statistics.mean(r["latency_ms"] for r in rows)) if rows else 0,
            }
        )
        logger.info("ablation_config_done", **{k: v for k, v in ablation[-1].items() if k != "mode"})
        if name == production:
            per_item = [
                {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items() if k != "latency_ms"}
                for r in rows
            ]
    return ablation, per_item, production_sources


def _by_type(per_item: list[dict]) -> dict:
    """Production passage hit and MRR per question type."""
    out: dict[str, dict] = {}
    for kind in sorted({r["type"] for r in per_item}):
        rows = [r for r in per_item if r["type"] == kind]
        out[kind] = {
            "questions": len(rows),
            "passage_hit_at_k": _mean([r["passage_hit"] for r in rows]),
            "mrr": _mean([r["passage_rr"] for r in rows]),
        }
    return out


def _retrieval_section(items: list[dict], ablation: list[dict], per_item: list[dict]) -> dict:
    return {
        "num_questions": len(items),
        "top_k": settings.top_k,
        "production_config": production_config(),
        "note": (
            f"With {len(items)} questions, one question moves a rate by "
            f"{100 / max(len(items), 1):.1f} points, so gaps of that size between configurations are within noise."
        ),
        "ablation": ablation,
        "by_type": _by_type(per_item),
        "items": per_item,
    }


def evaluate_retrieval(items: list[dict]) -> tuple[dict, dict | None, dict, dict]:
    """Ablation and gate abstention. Returns (core retrieval, hard retrieval, abstention, prompt stats)."""
    from backend.generation.generator import build_prompt
    from backend.generation.prompts import SYSTEM_PROMPT
    from backend.retrieval.retriever import retrieve_full

    core = [i for i in items if not _is_out_of_scope(i) and not _is_hard(i)]
    hard = [i for i in items if not _is_out_of_scope(i) and _is_hard(i)]
    out_core = [i for i in items if _is_out_of_scope(i) and not _is_in_domain_unanswerable(i)]
    out_domain = [i for i in items if _is_in_domain_unanswerable(i)]

    # Warm the models so the first question does not carry the load time.
    retrieve_full("warm up", "all", settings.top_k, mode="hybrid", rerank=True)

    core_ablation, core_items, sources_by_id = _run_ablation(core)
    retrieval = _retrieval_section(core, core_ablation, core_items)
    retrieval_hard = None
    hard_items: list[dict] = []
    if hard:
        hard_ablation, hard_items, hard_sources = _run_ablation(hard)
        sources_by_id.update(hard_sources)
        retrieval_hard = _retrieval_section(hard, hard_ablation, hard_items)

    def gate(group: list[dict]) -> list[dict]:
        rows = []
        for item in group:
            result = retrieve_full(item["question"], item.get("jurisdiction", "all"), settings.top_k, mode="hybrid", rerank=True)
            sources_by_id[item["id"]] = [] if result.abstain else result.sources
            rows.append(
                {"id": item["id"], "question": item["question"], "top_score": result.top_score, "declined": result.abstain}
            )
        return rows

    out_rows, domain_rows = gate(out_core), gate(out_domain)
    in_scores = [r["top_score"] for r in core_items if r["top_score"] is not None]
    out_scores = [r["top_score"] for r in out_rows if r["top_score"] is not None]

    abstention = abstention_stats(in_scores, out_scores, settings.abstain_threshold)
    abstention["out_of_scope_items"] = out_rows
    hard_scores = [r["top_score"] for r in hard_items if r["top_score"] is not None]
    abstention["hard_in_scope_questions"] = len(hard_scores)
    abstention["hard_in_scope_answered"] = sum(1 for s in hard_scores if s >= settings.abstain_threshold)
    abstention["in_domain_unanswerable"] = {
        "questions": len(domain_rows),
        "declined_by_gate": sum(1 for r in domain_rows if r["declined"]),
        "items": domain_rows,
        "note": (
            "In-domain questions the corpus cannot answer are on topic, so the gate is not expected to catch "
            "most of them. Whether the generator then declines is measured in the generation section."
        ),
    }
    abstention["note"] = (
        "The threshold was chosen on the core question set, so the core rates are an upper bound "
        "on what to expect from unseen questions."
    )

    # Prompt sizes for the cost estimate: what each question would send to the model.
    prompt_chars = []
    for item in items:
        sources = sources_by_id.get(item["id"]) or []
        if sources:
            prompt = build_prompt(item["question"], sources, item.get("jurisdiction", "all"))
            prompt_chars.append(len(SYSTEM_PROMPT) + len(prompt))
    prompt_stats = {
        "llm_calls": len(prompt_chars),
        "mean_prompt_chars": round(statistics.mean(prompt_chars)) if prompt_chars else 0,
    }
    return retrieval, retrieval_hard, abstention, prompt_stats


def _recorded_token_means() -> tuple[float, float, int] | None:
    """Mean input and output tokens over the answers recorded for the demo (real Gemini usage)."""
    path = _ROOT / "frontend" / "demo-data.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    usages = [q["response"].get("usage") for q in data.get("queries", []) if q["response"].get("usage")]
    usages = [u for u in usages if u.get("input_tokens") and u.get("output_tokens")]
    if not usages:
        return None
    return (
        statistics.mean(u["input_tokens"] for u in usages),
        statistics.mean(u["output_tokens"] for u in usages),
        len(usages),
    )


def cost_estimate(prompt_stats: dict) -> dict:
    """Section 3 cost, from the questions the gate passes and real recorded token counts."""
    from backend.generation.prompts import JUDGE_PROMPT

    recorded = _recorded_token_means()
    if recorded:
        input_tokens, output_tokens, samples = recorded
        basis = (
            f"Tokens per answer are the means measured on the {samples} answers recorded for the demo "
            f"({input_tokens:.0f} in, {output_tokens:.0f} out); the mean prompt for this golden set is "
            f"{prompt_stats['mean_prompt_chars']} characters."
        )
    else:  # about four characters per token for English text
        input_tokens, output_tokens = prompt_stats["mean_prompt_chars"] / 4, 600.0
        basis = "Estimated at four characters per token and 600 output tokens per answer."
    judge_tokens = len(JUDGE_PROMPT) / 4
    return {
        "basis": basis,
        "prices_note": (
            "Prices are list prices in USD per million tokens: Anthropic's for Claude (November 2026), "
            "Google's paid tier for Gemini (2025). Claude output tokens include thinking tokens, which "
            "these estimates do not count. A local Ollama model costs nothing."
        ),
        "prices_usd_per_m": {m: {"input": p[0], "output": p[1]} for m, p in PRICES_USD_PER_M.items()},
        "usd_by_model_order": list(PRICES_USD_PER_M),
        "without_judge": estimate_generation_cost(prompt_stats["llm_calls"], input_tokens, output_tokens, False, judge_tokens),
        "with_judge": estimate_generation_cost(prompt_stats["llm_calls"], input_tokens, output_tokens, True, judge_tokens),
    }


# --- Section 3: generation (LLM) -------------------------------------------------

def _judge(question: str, answer: str, facts: list[str]) -> float | None:
    from backend.generation.llm_provider import get_judge_provider
    from backend.generation.prompts import JUDGE_PROMPT

    try:
        prompt = JUDGE_PROMPT.format(question=question, facts="; ".join(facts), answer=answer)
        return _parse_judge_score(get_judge_provider().generate("You are a strict evaluation judge.", prompt))
    except Exception as e:  # noqa: BLE001
        logger.error("judge_failed", error=str(e)[:200])
        return None


def summarize_generation(answer_rows: list[dict], abstain_rows: list[dict]) -> dict:
    """Aggregate per-question rows into the scorecard metrics (pure)."""
    def avg(rows: list[dict], key: str) -> float | None:
        values = [r[key] for r in rows if r.get(key) is not None]
        return _mean(values) if values else None

    answered = [r for r in answer_rows if r["outcome"] == "answered"]
    claims = sum(r.get("total_claims", 0) for r in answered)
    supported = sum(r.get("supported_claims", 0) for r in answered)
    declined_gate = sum(1 for r in abstain_rows if r["outcome"] == "gate")
    declined_model = sum(1 for r in abstain_rows if r["outcome"] == "model")
    by_subset = {}
    for subset in ("core", "hard"):
        rows = [r for r in answered if r.get("subset") == subset]
        if rows:
            by_subset[subset] = {
                "questions": len(rows),
                "groundedness": avg(rows, "groundedness"),
                "fact_accuracy": avg(rows, "fact_accuracy"),
                "citation_precision": avg(rows, "citation_precision"),
            }
    return {
        "answerable_questions": len(answer_rows),
        "answered": len(answered),
        "groundedness": avg(answered, "groundedness"),
        "supported_claim_share": round(supported / claims, 3) if claims else None,
        "citation_coverage": avg(answered, "citation_coverage"),
        "citation_precision": avg(answered, "citation_precision"),
        "answers_with_invalid_citation": sum(1 for r in answered if r.get("invalid_citations")),
        "fact_accuracy": avg(answered, "fact_accuracy"),
        "judge_quality": avg(answered, "judge_quality"),
        "wrongly_declined": sum(1 for r in answer_rows if r["outcome"] in ("gate", "model")),
        "should_abstain_questions": len(abstain_rows),
        "declined_by_gate": declined_gate,
        "declined_by_model": declined_model,
        "abstention_rate": round((declined_gate + declined_model) / len(abstain_rows), 3) if abstain_rows else None,
        "mean_latency_ms": round(statistics.mean(r["latency_ms"] for r in answered)) if answered else None,
        "by_subset": by_subset,
    }


def _outcome(result: dict) -> str:
    if result["answer_mode"] == "abstained":
        return "gate"
    return "model" if is_model_decline(result["answer"]) else "answered"


def _answer_row(item: dict, result: dict, judge: float | None) -> dict:
    """One answerable question's scorecard row, from a pipeline result (pure)."""
    row: dict = {
        "id": item["id"],
        "subset": "hard" if _is_hard(item) else "core",
        "type": item.get("type", "core"),
        "outcome": _outcome(result),
        "latency_ms": result.get("processing_time_ms"),
    }
    if result["answer_mode"] == "generated":
        grounding = result.get("grounding") or {}
        citations = result.get("citations") or {}
        row.update(
            groundedness=grounding.get("score", 0.0),
            supported_claims=grounding.get("verified_claims", 0),
            partial_claims=grounding.get("partial_claims", 0),
            unsupported_claims=grounding.get("unsupported_claims", 0),
            total_claims=grounding.get("total_claims", 0),
            citation_coverage=grounding.get("citation_coverage"),
            citation_precision=grounding.get("citation_precision"),
            invalid_citations=len(citations.get("invalid_citations", [])),
            fact_accuracy=round(_fact_accuracy(result["answer"], item.get("expected_facts", [])), 3),
            judge_quality=round(judge, 3) if judge is not None else None,
            output_tokens=(result.get("usage") or {}).get("output_tokens"),
        )
    return row


def _answer_record(item: dict, kind: str, result: dict, judge: float | None) -> dict:
    """What a run keeps per question so it can be audited and re-scored later:
    the answer exactly as the model wrote it and the passages it was given."""
    return {
        "id": item["id"],
        "kind": kind,
        "question": item["question"],
        "jurisdiction": item.get("jurisdiction", "all"),
        "answer_mode": result["answer_mode"],
        "answer": result["answer"],
        "sources": [
            {
                "source_title": s["title"], "country": s["country"], "year": s["year"], "page": s.get("page"),
                "section": s.get("section"), "provenance": s.get("provenance"),
                "relevance_score": s.get("relevance_score"), "text": s.get("full_text") or s.get("snippet", ""),
            }
            for s in result.get("sources", [])
        ],
        "usage": result.get("usage"),
        "processing_time_ms": result.get("processing_time_ms"),
        "judge_quality": judge,
    }


def rescore_generation(answers_path: Path, items: list[dict], previous: dict | None) -> dict:
    """Re-score a saved run with the current claim check. No LLM call is made.

    The answers and passages come from ``answers_path`` (written by
    ``--save-answers``); grounding, citations and expected facts are computed
    again by today's code, and the judge ratings recorded at the time are
    kept. Run details (model, tokens, cost, date) are carried over from the
    scorecard the run produced.
    """
    from backend.pipeline import verify_answer

    by_id = {i["id"]: i for i in items}
    answer_rows: list[dict] = []
    abstain_rows: list[dict] = []
    for line in answers_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        item = by_id.get(rec["id"])
        if item is None:  # the question has left the golden set since the run
            continue
        result = dict(rec)
        if rec["answer_mode"] == "generated":
            result.update(verify_answer(rec["question"], rec["answer"], rec["sources"], rec["jurisdiction"]))
        if rec["kind"] == "answer":
            answer_rows.append(_answer_row(item, result, rec.get("judge_quality")))
        else:
            abstain_rows.append({"id": item["id"], "type": item.get("type", "out_of_scope"), "outcome": _outcome(result)})
    return {
        **(previous or {}),
        "num_questions": len(answer_rows) + len(abstain_rows),
        "rescored_at": datetime.now(UTC).isoformat(),
        "rescored_from": answers_path.name,
        **summarize_generation(answer_rows, abstain_rows),
        "items": answer_rows,
        "abstain_items": abstain_rows,
    }


def evaluate_generation(
    items: list[dict],
    use_judge: bool,
    delay: float,
    limit: int | None,
    max_usd: float | None = None,
    checkpoint: Path | None = None,
    answers_path: Path | None = None,
) -> dict:
    """Run the full pipeline and score the answers.

    Answerable questions are scored for faithfulness, correctness and
    citations; should-decline questions for whether they were declined. Stops
    at the first answer the LLM could not generate (quota or outage) and
    reports how far it got, instead of padding the averages with fallbacks.
    With ``max_usd`` it also stops once the estimated spend so far passes it.
    Tokens and cost cover every LLM call in the run, judge calls included.
    With ``checkpoint`` each scored question is appended to that JSONL file
    with its token counts, and a rerun skips the questions already in it, so
    a crash does not repeat paid calls. Totals include the carried-over rows.
    """
    from backend.generation.llm_provider import USAGE, judge_model_name
    from backend.pipeline import answer_question

    USAGE.reset()
    model = active_model_name()

    def spent() -> float | None:
        u = USAGE.snapshot()
        return usd_for(model, u["input_tokens"], u["output_tokens"])

    def over_budget() -> bool:
        nonlocal stopped_reason
        cost = spent()
        if max_usd is not None and cost is not None and cost > max_usd:
            stopped_reason = f"budget: estimated spend USD {cost:.2f} passed the USD {max_usd:.2f} limit"
            logger.warning("generation_eval_stopped", reason=stopped_reason)
            return True
        return False

    answerable = [i for i in items if not _is_out_of_scope(i)]
    if limit is not None:
        answerable = answerable[:limit]
    should_abstain = [i for i in items if _is_out_of_scope(i)]

    answer_rows: list[dict] = []
    abstain_rows: list[dict] = []
    stopped_reason: str | None = None
    done: set[str] = set()
    if checkpoint is not None and checkpoint.exists():
        for line in checkpoint.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            saved = json.loads(line)
            (answer_rows if saved["kind"] == "answer" else abstain_rows).append(saved["row"])
            done.add(saved["row"]["id"])
            u = saved["usage"]
            USAGE.add(u["calls"], u["input_tokens"], u["output_tokens"])
        logger.info("generation_eval_resumed", carried_over=len(done), usage=USAGE.snapshot())

    def keep(item: dict, kind: str, result: dict, judge: float | None = None) -> None:
        if answers_path is None:
            return
        answers_path.parent.mkdir(parents=True, exist_ok=True)
        with answers_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(_answer_record(item, kind, result, judge), ensure_ascii=False) + "\n")

    def save(kind: str, row: dict, before: dict) -> None:
        if checkpoint is None:
            return
        after = USAGE.snapshot()
        usage = {k: after[k] - before[k] for k in after}
        with checkpoint.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"kind": kind, "row": row, "usage": usage}) + "\n")

    def run(item: dict) -> dict | None:
        nonlocal stopped_reason
        result = asyncio.run(
            answer_question(
                item["question"], item.get("jurisdiction", "all"), settings.top_k,
                include_full_context=answers_path is not None,
            )
        )
        if result["answer_mode"] == "extractive":
            stopped_reason = result.get("notice") or "extractive"
            logger.warning("generation_eval_stopped", id=item["id"], reason=stopped_reason)
            return None
        if delay and result["answer_mode"] == "generated":
            time.sleep(delay)
        return result

    for item in answerable:
        if item["id"] in done:
            continue
        if over_budget():
            break
        before = USAGE.snapshot()
        result = run(item)
        if result is None:
            break
        judge = None
        if use_judge and result["answer_mode"] == "generated" and _outcome(result) == "answered":
            judge = _judge(item["question"], result["answer"], item.get("expected_facts", []))
        row = _answer_row(item, result, judge)
        keep(item, "answer", result, judge)
        answer_rows.append(row)
        save("answer", row, before)
        logger.info("generation_evaluated", id=item["id"], outcome=row["outcome"], groundedness=row.get("groundedness"))

    if stopped_reason is None:
        for item in should_abstain:
            if item["id"] in done:
                continue
            if over_budget():
                break
            before = USAGE.snapshot()
            result = run(item)
            if result is None:
                break
            row = {"id": item["id"], "type": item.get("type", "out_of_scope"), "outcome": _outcome(result)}
            keep(item, "abstain", result)
            abstain_rows.append(row)
            save("abstain", row, before)

    judge_model = judge_model_name()
    usage = USAGE.snapshot()
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "model": model,
        "num_questions": len(answer_rows) + len(abstain_rows),
        "stopped_early": stopped_reason,
        "judge_enabled": use_judge,
        "judge_model": judge_model if use_judge else None,
        "judge_note": (
            "The judge is the same model as the generator, so treat it as a soft signal."
            if judge_model == model
            else f"The judge is {judge_model}."
        ),
        "usage": {
            **usage,
            "usd": spent(),
            "max_usd": max_usd,
            "note": "Measured from the API's token counts for every call in the run (answers and judge), "
            f"priced at the list price of {model}.",
        },
        "decline_note": "A model decline is detected by a pattern match on the Direct Answer section (is_model_decline).",
        **summarize_generation(answer_rows, abstain_rows),
        "items": answer_rows,
        "abstain_items": abstain_rows,
    }


# --- Scorecard -------------------------------------------------------------------

def build_scorecard(
    retrieval: dict,
    abstention: dict,
    generation: dict | None,
    retrieval_hard: dict | None = None,
    cost: dict | None = None,
    golden_version: str | None = None,
) -> dict:
    from backend.retrieval.vector_store import get_corpus_stats

    corpus = get_corpus_stats()
    production = next(a for a in retrieval["ablation"] if a["name"] == production_config())
    production_hard = (
        next(a for a in retrieval_hard["ablation"] if a["name"] == production_config()) if retrieval_hard else None
    )
    gen_ok = bool(generation and generation.get("num_questions"))
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "version": "4.0",
        "golden_set_version": golden_version,
        "corpus": {k: corpus[k] for k in ("documents", "chunks", "official_documents", "synthetic_documents")},
        "config": {
            "embedding_model": settings.embedding_model,
            "reranker_model": settings.reranker_model,
            "top_k": settings.top_k,
            "fetch_k": settings.fetch_k,
            "rrf_k": settings.rrf_k,
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
            "abstain_threshold": settings.abstain_threshold,
            "grounding_threshold": settings.grounding_threshold,
        },
        "summary": {
            "hit_at_k": production["hit_at_k"],
            "passage_hit_at_k": production["passage_hit_at_k"],
            "mrr": production["mrr"],
            "hard_passage_hit_at_k": production_hard["passage_hit_at_k"] if production_hard else None,
            "hard_mrr": production_hard["mrr"] if production_hard else None,
            "hard_all_groups_hit_at_k": production_hard["all_groups_hit_at_k"] if production_hard else None,
            "out_of_scope_decline_rate": abstention["out_of_scope_decline_rate"],
            "in_scope_answer_rate": abstention["in_scope_answer_rate"],
            "groundedness": generation.get("groundedness") if gen_ok else None,
            "citation_precision": generation.get("citation_precision") if gen_ok else None,
            "fact_accuracy": generation.get("fact_accuracy") if gen_ok else None,
            "judge_quality": generation.get("judge_quality") if gen_ok else None,
            "abstention_rate": generation.get("abstention_rate") if gen_ok else None,
        },
        "retrieval": retrieval,
        "retrieval_hard": retrieval_hard,
        "abstention": abstention,
        "generation": generation,
        "generation_cost_estimate": cost,
    }


def _pct(value: float | None) -> str:
    return f"{value:.1%}" if value is not None else "n/a"


def _ablation_table(r: dict, k: int, groups: bool) -> list[str]:
    head = f"| Configuration | Doc hit@1 | Doc hit@{k} | Passage hit@{k} |"
    sep = "|---|---|---|---|"
    if groups:
        head += f" All instruments@{k} (multi-hop) |"
        sep += "---|"
    head += " MRR | Official share | Latency |"
    sep += "---|---|---|"
    lines = [head, sep]
    for row in r["ablation"]:
        name = f"**{row['name']}**" if row["name"] == r["production_config"] else row["name"]
        passage = _pct(row["passage_hit_at_k"])
        ci = row.get("passage_hit_ci95")
        if ci:
            passage += f" ({ci[0]:.0%} to {ci[1]:.0%})"
        cells = [name, _pct(row["hit_at_1"]), _pct(row["hit_at_k"]), passage]
        if groups:
            cells.append(_pct(row.get("all_groups_hit_at_k")))
        cells += [f"{row['mrr']:.3f}", _pct(row["official_share"]), f"{row['mean_latency_ms']} ms"]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _render_generation(g: dict | None, cost: dict | None) -> list[str]:
    if not g or not g.get("num_questions"):
        lines = [
            "Not run yet: needs an LLM. No paid API call was made for this scorecard. Run it with "
            "`python scripts/evaluate.py --max-usd 3` (Claude, needs `ANTHROPIC_API_KEY`) or "
            "`LLM_PROVIDER=ollama python scripts/evaluate.py --no-judge` (a local model, free).",
        ]
        if cost:
            wo, wj = cost["without_judge"], cost["with_judge"]
            lines += [
                "",
                f"Estimated cost of one full run: {wo['llm_calls']} LLM calls (questions the gate declines make none), "
                f"about {wo['input_tokens']:,} input and {wo['output_tokens']:,} output tokens without the judge.",
                "",
                "| Model | Without judge | With judge |",
                "|---|---|---|",
                *[
                    f"| `{m}` | USD {wo['usd_by_model'][m]:.2f} | USD {wj['usd_by_model'][m]:.2f} |"
                    for m in cost["usd_by_model_order"]
                ],
                "",
                cost["basis"] + " " + cost["prices_note"],
            ]
        return lines
    lines = [
        f"{g['num_questions']} questions run through `{g['model']}` on {g['generated_at'][:10]}: "
        f"{g['answerable_questions']} answerable, {g['should_abstain_questions']} that should be declined."
        + (f" Run stopped early: {g['stopped_early']}" if g.get("stopped_early") else ""),
        "",
        "| Metric | Score |",
        "|---|---|",
        f"| Faithfulness: groundedness (weighted share of claims supported by the passages) | {_pct(g['groundedness'])} |",
        f"| Faithfulness: claims fully supported | {_pct(g['supported_claim_share'])} |",
        f"| Correctness: expected facts present in the answer | {_pct(g['fact_accuracy'])} |",
    ]
    if g.get("judge_quality") is not None:
        lines.append(f"| Correctness: LLM judge rating | {_pct(g['judge_quality'])} |")
    lines += [
        f"| Citation precision (the cited passage supports the claim) | {_pct(g['citation_precision'])} |",
        f"| Citation coverage (claims carrying a citation) | {_pct(g['citation_coverage'])} |",
        f"| Answers citing a passage number that does not exist | {g['answers_with_invalid_citation']} of {g['answered']} |",
        f"| Abstention: should-decline questions declined (gate {g['declined_by_gate']}, model {g['declined_by_model']}) | "
        f"{_pct(g['abstention_rate'])} |",
        f"| Answerable questions wrongly declined | {g['wrongly_declined']} of {g['answerable_questions']} |",
        "",
        f"Mean end-to-end latency {g['mean_latency_ms']} ms. {g['judge_note']} {g['decline_note']}",
    ]
    u = g.get("usage")
    if u and u.get("calls"):
        cost = f"USD {u['usd']:.2f}" if u.get("usd") is not None else "not priced"
        lines += [
            "",
            f"Run cost: {u['calls']} LLM calls, {u['input_tokens']:,} input and {u['output_tokens']:,} output tokens, "
            f"{cost}. {u['note']}",
        ]
    subsets = g.get("by_subset") or {}
    if subsets:
        lines += ["", "| Subset | Answered | Groundedness | Expected facts | Citation precision |", "|---|---|---|---|---|"]
        lines += [
            f"| {name} | {v['questions']} | {_pct(v['groundedness'])} | {_pct(v['fact_accuracy'])} | "
            f"{_pct(v['citation_precision'])} |"
            for name, v in subsets.items()
        ]
    return lines


def render_markdown(card: dict) -> str:
    r, rh, a, c = card["retrieval"], card.get("retrieval_hard"), card["abstention"], card["corpus"]
    k = r["top_k"]
    lines = [
        "# LEXAURA evaluation scorecard",
        "",
        f"Generated {card['generated_at'][:10]} by `python scripts/evaluate.py`. Golden set version "
        f"{card.get('golden_set_version') or 'n/a'}. Corpus: {c['documents']} documents "
        f"({c['official_documents']} official, {c['synthetic_documents']} synthetic summaries), {c['chunks']} chunks.",
        f"Embeddings `{card['config']['embedding_model']}`, reranker `{card['config']['reranker_model']}`, top_k {k}.",
        "",
        "## 1. Retrieval ablation, core set",
        "",
        f"{r['num_questions']} answerable questions from the 3.0 set. No LLM involved, so this section is deterministic.",
        "",
        *_ablation_table(r, k, groups=False),
        "",
        f"Bold is the production configuration. Doc hit: an expected instrument is in the top {k}. "
        "Passage hit: a returned passage is from an expected instrument and contains an expected fact. "
        "MRR is over the first passage hit. The range after each passage hit rate is its 95% Wilson interval. "
        + r.get("note", ""),
        "",
    ]
    if rh:
        lines += [
            "## 1b. Retrieval ablation, hard set",
            "",
            f"{rh['num_questions']} answerable hard questions: multi-hop (two instruments needed), negation and "
            f"exception questions, and paraphrases with little word overlap. All instruments@{k}: every "
            f"instrument a multi-hop question needs is in the top {k}.",
            "",
            *_ablation_table(rh, k, groups=True),
            "",
            "Production configuration by question type:",
            "",
            f"| Type | Questions | Passage hit@{k} | MRR |",
            "|---|---|---|---|",
            *[
                f"| {kind} | {v['questions']} | {_pct(v['passage_hit_at_k'])} | {v['mrr']:.3f} |"
                for kind, v in rh["by_type"].items()
            ],
            "",
            rh.get("note", ""),
            "",
        ]
    dom = a.get("in_domain_unanswerable") or {}
    lines += [
        "## 2. Abstention at the relevance gate",
        "",
        f"Relevance threshold {a['threshold']} on the best reranked passage. No LLM involved.",
        "",
        "| Question type | Count | Correct behaviour | Rate |",
        "|---|---|---|---|",
        f"| Core, answerable (should pass) | {a['in_scope_questions']} | {a['in_scope_answered']} passed | {_pct(a['in_scope_answer_rate'])} |",
    ]
    if a.get("hard_in_scope_questions"):
        hq, ha = a["hard_in_scope_questions"], a["hard_in_scope_answered"]
        lines.append(f"| Hard, answerable (should pass) | {hq} | {ha} passed | {_pct(ha / hq)} |")
    lines.append(
        f"| Out of scope (should decline) | {a['out_of_scope_questions']} | {a['out_of_scope_declined']} declined | "
        f"{_pct(a['out_of_scope_decline_rate'])} |"
    )
    if dom.get("questions"):
        lines.append(
            f"| In-domain, not in corpus (decline expected from the generator) | {dom['questions']} | "
            f"{dom['declined_by_gate']} declined at the gate | {_pct(dom['declined_by_gate'] / dom['questions'])} |"
        )
    lines += [
        "",
        f"Lowest core answerable score {a['lowest_in_scope_score']}; highest out-of-scope score "
        f"{a['highest_out_of_scope_score']}. {a['note']}",
    ]
    if dom.get("questions"):
        lines += ["", dom["note"]]
    lines += ["", "## 3. Generation", ""]
    g = card.get("generation") or {}
    if g.get("num_questions") and g.get("generated_at", "")[:10] != card["generated_at"][:10]:
        lines += [
            f"Carried over from the generation run of {g['generated_at'][:10]}. Sections 1 and 2 above were "
            f"re-measured on {card['generated_at'][:10]} without calling the model, so the numbers below describe "
            "that earlier run and were scored by the harness as it was then."
            + (f" Re-scored from saved answers on {g['rescored_at'][:10]}." if g.get("rescored_at") else ""),
            "",
        ]
    lines += _render_generation(card["generation"], card.get("generation_cost_estimate"))
    return "\n".join(lines) + "\n"


def write_scorecard(card: dict) -> None:
    SCORECARD_JSON.parent.mkdir(parents=True, exist_ok=True)
    SCORECARD_JSON.write_text(json.dumps(card, indent=2), encoding="utf-8")
    SCORECARD_MD.write_text(render_markdown(card), encoding="utf-8")


def _previous_generation() -> dict | None:
    if not SCORECARD_JSON.exists():
        return None
    try:
        return json.loads(SCORECARD_JSON.read_text(encoding="utf-8")).get("generation")
    except Exception:  # noqa: BLE001
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the LEXAURA evaluation harness.")
    parser.add_argument("--retrieval-only", action="store_true", help="Skip the generation section (no LLM calls).")
    parser.add_argument(
        "--estimate-cost", action="store_true", help="Same as --retrieval-only; the cost estimate is always written."
    )
    parser.add_argument("--limit", type=int, default=None, help="Generation: evaluate only the first N answerable questions.")
    parser.add_argument("--no-judge", action="store_true", help="Generation: skip the LLM judge.")
    parser.add_argument("--delay", type=float, default=0.0, help="Generation: seconds to pause between LLM calls.")
    parser.add_argument(
        "--checkpoint", type=Path, default=None,
        help="Generation: append each scored question to this JSONL file and skip those already in it.",
    )
    parser.add_argument(
        "--save-answers", type=Path, default=None,
        help="Generation: append every answer and the passages it was given to this JSONL file.",
    )
    parser.add_argument(
        "--rescore", type=Path, default=None,
        help="Re-score the answers in this JSONL file with the current claim check. Makes no LLM call.",
    )
    parser.add_argument(
        "--max-usd", type=float, default=None, help="Generation: stop once the estimated spend passes this many USD."
    )
    args = parser.parse_args()

    setup_logging()
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    items = golden["items"]

    retrieval, retrieval_hard, abstention, prompt_stats = evaluate_retrieval(items)
    cost = cost_estimate(prompt_stats)
    if args.rescore:
        generation = rescore_generation(args.rescore, items, _previous_generation())
    elif args.retrieval_only or args.estimate_cost:
        generation = _previous_generation()
    else:
        generation = evaluate_generation(
            items, use_judge=not args.no_judge, delay=args.delay, limit=args.limit, max_usd=args.max_usd,
            checkpoint=args.checkpoint, answers_path=args.save_answers,
        )

    card = build_scorecard(retrieval, abstention, generation, retrieval_hard, cost, golden.get("version"))
    write_scorecard(card)
    print(render_markdown(card))
    print(f"Wrote {SCORECARD_JSON.relative_to(_ROOT)} and {SCORECARD_MD.relative_to(_ROOT)}")

    from backend.retrieval.vector_store import close_qdrant_client

    close_qdrant_client()


if __name__ == "__main__":
    main()
