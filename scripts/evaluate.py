"""LEXAURA evaluation harness.

Three sections, written to ``eval/scorecard.json`` (served by
``/api/eval/scorecard``) and ``eval/SCORECARD.md``:

1. **Retrieval ablation** (no LLM). The same questions run through five
   retriever configurations (dense, BM25, hybrid, dense + rerank, hybrid +
   rerank) so each stage's contribution is a measured number. Metrics:

   * document hit@k: an expected instrument is among the top k passages
   * passage hit@k: a top-k passage is from an expected instrument AND contains
     an expected fact (a stricter test than the title alone)
   * MRR over the first passage hit
   * share of returned passages that are official text, and mean latency

2. **Abstention** (no LLM). Out-of-scope questions must be declined and in-scope
   questions must not be. Both are decided by the relevance gate on the best
   reranked passage, so this is measured from retrieval alone.

3. **Generation** (needs the LLM). Groundedness, citation coverage and
   precision, fact accuracy and an LLM-judge rating, through the same pipeline
   the API uses.

Sections 1 and 2 are deterministic and free, so they cover the full golden set
on every run. Section 3 is limited by API quota; a retrieval-only run keeps the
generation section from the previous scorecard.

    python scripts/evaluate.py --retrieval-only      # sections 1 and 2
    python scripts/evaluate.py --limit 15 --no-judge # plus generation on 15 questions
    python scripts/evaluate.py                       # everything, with the judge
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from backend.config import settings  # noqa: E402
from backend.utils.logger import get_logger, setup_logging  # noqa: E402

logger = get_logger("evaluate")

GOLDEN_PATH = _ROOT / "eval" / "golden_set.json"
SCORECARD_JSON = _ROOT / "eval" / "scorecard.json"
SCORECARD_MD = _ROOT / "eval" / "SCORECARD.md"

# (name, retrieval mode, rerank). The last entry is the production configuration.
ABLATION_CONFIGS: list[tuple[str, str, bool]] = [
    ("Dense only", "dense", False),
    ("BM25 only", "bm25", False),
    ("Hybrid (RRF)", "hybrid", False),
    ("Dense + rerank", "dense", True),
    ("Hybrid + rerank", "hybrid", True),
]
PRODUCTION_CONFIG = "Hybrid + rerank"


# --- Pure helpers (unit tested) -------------------------------------------------

def _matches_any(title: str, keywords: list[str]) -> bool:
    t = title.lower()
    return any(kw.lower() in t for kw in keywords)


def _normalize(text: str) -> str:
    """Lowercase and strip thousands separators so '5,000,000' matches '5000000'."""
    return text.lower().replace(",", "")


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


def _is_out_of_scope(item: dict) -> bool:
    return item.get("expected_behavior") == "abstain"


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


# --- Section 1 and 2: retrieval (no LLM) ---------------------------------------

def evaluate_retrieval(items: list[dict]) -> tuple[dict, dict]:
    """Run the ablation and the abstention check. Returns (retrieval, abstention)."""
    from backend.retrieval.retriever import retrieve_full

    in_scope = [i for i in items if not _is_out_of_scope(i)]
    out_scope = [i for i in items if _is_out_of_scope(i)]

    # Warm the models so the first question does not carry the load time.
    retrieve_full("warm up", "all", settings.top_k, mode="hybrid", rerank=True)

    ablation = []
    per_item: list[dict] = []
    for name, mode, rerank in ABLATION_CONFIGS:
        rows = []
        for item in in_scope:
            t0 = time.perf_counter()
            result = retrieve_full(
                item["question"], item.get("jurisdiction", "all"), settings.top_k, mode=mode, rerank=rerank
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
                    "jurisdiction": item.get("jurisdiction", "all"),
                    "doc_hit": doc_hit,
                    "hit_at_1": 1.0 if doc_rr == 1.0 else 0.0,
                    "doc_rr": round(doc_rr, 3),
                    "passage_hit": passage_hit,
                    "passage_rr": round(passage_rr, 3),
                    "official_share": (
                        sum(1 for s in sources if s.get("provenance") == "official_document") / len(sources)
                        if sources else 0.0
                    ),
                    "top_score": result.top_score,
                    "latency_ms": latency_ms,
                }
            )
        ablation.append(
            {
                "name": name,
                "mode": mode,
                "rerank": rerank,
                "hit_at_1": _mean([r["hit_at_1"] for r in rows]),
                "hit_at_k": _mean([r["doc_hit"] for r in rows]),
                "passage_hit_at_k": _mean([r["passage_hit"] for r in rows]),
                "mrr": _mean([r["passage_rr"] for r in rows]),
                "official_share": _mean([r["official_share"] for r in rows]),
                "mean_latency_ms": round(statistics.mean(r["latency_ms"] for r in rows)) if rows else 0,
            }
        )
        logger.info("ablation_config_done", **{k: v for k, v in ablation[-1].items() if k != "mode"})
        if name == PRODUCTION_CONFIG:
            per_item = [
                {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items() if k != "latency_ms"}
                for r in rows
            ]

    in_scores = [r["top_score"] for r in per_item if r["top_score"] is not None]
    out_rows = []
    for item in out_scope:
        result = retrieve_full(item["question"], item.get("jurisdiction", "all"), settings.top_k, mode="hybrid", rerank=True)
        out_rows.append(
            {"id": item["id"], "question": item["question"], "top_score": result.top_score, "declined": result.abstain}
        )
    out_scores = [r["top_score"] for r in out_rows if r["top_score"] is not None]

    abstention = abstention_stats(in_scores, out_scores, settings.abstain_threshold)
    abstention["out_of_scope_items"] = out_rows
    abstention["note"] = (
        "The threshold was chosen on this same question set, so these rates are an upper bound "
        "on what to expect from unseen questions."
    )

    retrieval = {
        "num_questions": len(in_scope),
        "top_k": settings.top_k,
        "production_config": PRODUCTION_CONFIG,
        "note": (
            f"With {len(in_scope)} questions, one question moves a rate by "
            f"{100 / max(len(in_scope), 1):.1f} points, so gaps of that size between configurations are within noise."
        ),
        "ablation": ablation,
        "items": per_item,
    }
    return retrieval, abstention


# --- Section 3: generation (LLM) -------------------------------------------------

def _judge(question: str, answer: str, facts: list[str]) -> float | None:
    from backend.generation.llm_provider import get_provider
    from backend.generation.prompts import JUDGE_PROMPT

    try:
        prompt = JUDGE_PROMPT.format(question=question, facts="; ".join(facts), answer=answer)
        return _parse_judge_score(get_provider().generate("You are a strict evaluation judge.", prompt))
    except Exception as e:  # noqa: BLE001
        logger.error("judge_failed", error=str(e)[:200])
        return None


def evaluate_generation(items: list[dict], use_judge: bool, delay: float) -> dict:
    """Run the full pipeline on in-scope questions and score the answers.

    Stops at the first answer the pipeline could not generate (quota or outage),
    and reports how many questions were completed instead of padding the
    averages with fallbacks.
    """
    from backend.pipeline import answer_question

    rows = []
    stopped_reason = None
    for item in [i for i in items if not _is_out_of_scope(i)]:
        result = asyncio.run(answer_question(item["question"], item.get("jurisdiction", "all"), settings.top_k))
        if result["answer_mode"] != "generated":
            stopped_reason = result.get("notice") or result["answer_mode"]
            logger.warning("generation_eval_stopped", id=item["id"], reason=stopped_reason)
            break
        grounding = result["grounding"] or {}
        citations = result["citations"] or {}
        facts = item.get("expected_facts", [])
        judge = _judge(item["question"], result["answer"], facts) if use_judge else None
        rows.append(
            {
                "id": item["id"],
                "jurisdiction": item.get("jurisdiction", "all"),
                "groundedness": grounding.get("score", 0.0),
                "supported_claims": grounding.get("verified_claims", 0),
                "partial_claims": grounding.get("partial_claims", 0),
                "unsupported_claims": grounding.get("unsupported_claims", 0),
                "total_claims": grounding.get("total_claims", 0),
                "citation_coverage": grounding.get("citation_coverage"),
                "citation_precision": grounding.get("citation_precision"),
                "invalid_citations": len(citations.get("invalid_citations", [])),
                "fact_accuracy": round(_fact_accuracy(result["answer"], facts), 3),
                "judge_quality": round(judge, 3) if judge is not None else None,
                "latency_ms": result["processing_time_ms"],
                "output_tokens": (result.get("usage") or {}).get("output_tokens"),
            }
        )
        logger.info("generation_evaluated", id=item["id"], groundedness=rows[-1]["groundedness"])
        if delay:
            time.sleep(delay)

    def avg(key: str) -> float | None:
        values = [r[key] for r in rows if r[key] is not None]
        return _mean(values) if values else None

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "model": settings.llm_model,
        "num_questions": len(rows),
        "stopped_early": stopped_reason,
        "judge_enabled": use_judge,
        "judge_note": "The judge is the same model family as the generator, so treat it as a soft signal.",
        "groundedness": avg("groundedness"),
        "citation_coverage": avg("citation_coverage"),
        "citation_precision": avg("citation_precision"),
        "answers_with_invalid_citation": sum(1 for r in rows if r["invalid_citations"]),
        "fact_accuracy": avg("fact_accuracy"),
        "judge_quality": avg("judge_quality"),
        "mean_latency_ms": round(statistics.mean(r["latency_ms"] for r in rows)) if rows else None,
        "items": rows,
    }


# --- Scorecard -------------------------------------------------------------------

def build_scorecard(retrieval: dict, abstention: dict, generation: dict | None) -> dict:
    from backend.retrieval.vector_store import get_corpus_stats

    corpus = get_corpus_stats()
    production = next(a for a in retrieval["ablation"] if a["name"] == PRODUCTION_CONFIG)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "version": "3.0",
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
            "out_of_scope_decline_rate": abstention["out_of_scope_decline_rate"],
            "in_scope_answer_rate": abstention["in_scope_answer_rate"],
            "groundedness": generation["groundedness"] if generation else None,
            "citation_precision": generation["citation_precision"] if generation else None,
            "fact_accuracy": generation["fact_accuracy"] if generation else None,
            "judge_quality": generation["judge_quality"] if generation else None,
        },
        "retrieval": retrieval,
        "abstention": abstention,
        "generation": generation,
    }


def _pct(value: float | None) -> str:
    return f"{value:.1%}" if value is not None else "n/a"


def render_markdown(card: dict) -> str:
    r, a, g, c = card["retrieval"], card["abstention"], card["generation"], card["corpus"]
    k = r["top_k"]
    lines = [
        "# LEXAURA evaluation scorecard",
        "",
        f"Generated {card['generated_at'][:10]}. Corpus: {c['documents']} documents "
        f"({c['official_documents']} official, {c['synthetic_documents']} synthetic summaries), {c['chunks']} chunks.",
        f"Embeddings `{card['config']['embedding_model']}`, reranker `{card['config']['reranker_model']}`, top_k {k}.",
        "",
        "## 1. Retrieval ablation",
        "",
        f"{r['num_questions']} in-scope questions. No LLM involved, so this section is deterministic.",
        "",
        f"| Configuration | Doc hit@1 | Doc hit@{k} | Passage hit@{k} | MRR | Official share | Latency |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in r["ablation"]:
        name = f"**{row['name']}**" if row["name"] == r["production_config"] else row["name"]
        lines.append(
            f"| {name} | {_pct(row['hit_at_1'])} | {_pct(row['hit_at_k'])} | {_pct(row['passage_hit_at_k'])} | "
            f"{row['mrr']:.3f} | {_pct(row['official_share'])} | {row['mean_latency_ms']} ms |"
        )
    lines += [
        "",
        f"Bold is the production configuration. Doc hit: an expected instrument is in the top {k}. "
        "Passage hit: a returned passage is from an expected instrument and contains an expected fact. "
        "MRR is over the first passage hit. " + r.get("note", ""),
        "",
        "## 2. Abstention",
        "",
        f"Relevance threshold {a['threshold']} on the best reranked passage.",
        "",
        "| Question type | Count | Correct behaviour | Rate |",
        "|---|---|---|---|",
        f"| In scope (should answer) | {a['in_scope_questions']} | {a['in_scope_answered']} answered | {_pct(a['in_scope_answer_rate'])} |",
        f"| Out of scope (should decline) | {a['out_of_scope_questions']} | {a['out_of_scope_declined']} declined | {_pct(a['out_of_scope_decline_rate'])} |",
        "",
        f"Lowest in-scope score {a['lowest_in_scope_score']}; highest out-of-scope score {a['highest_out_of_scope_score']}. {a['note']}",
        "",
        "## 3. Generation",
        "",
    ]
    if not g or not g["num_questions"]:
        lines.append("Not run yet. This section needs LLM quota: `python scripts/evaluate.py --limit 15 --no-judge`.")
    else:
        lines += [
            f"{g['num_questions']} questions answered by `{g['model']}` on {g['generated_at'][:10]}."
            + (f" Run stopped early: {g['stopped_early']}" if g.get("stopped_early") else ""),
            "",
            "| Metric | Score |",
            "|---|---|",
            f"| Groundedness (weighted share of claims supported by the passages) | {_pct(g['groundedness'])} |",
            f"| Citation coverage (claims carrying a citation) | {_pct(g['citation_coverage'])} |",
            f"| Citation precision (cited passage supports the claim) | {_pct(g['citation_precision'])} |",
            f"| Answers citing a passage number that does not exist | {g['answers_with_invalid_citation']} of {g['num_questions']} |",
            f"| Fact accuracy (expected facts present) | {_pct(g['fact_accuracy'])} |",
        ]
        if g.get("judge_quality") is not None:
            lines.append(f"| LLM judge quality | {_pct(g['judge_quality'])} |")
        lines += ["", f"Mean end-to-end latency {g['mean_latency_ms']} ms. {g['judge_note']}"]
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
    parser.add_argument("--limit", type=int, default=None, help="Generation: evaluate only the first N in-scope questions.")
    parser.add_argument("--no-judge", action="store_true", help="Generation: skip the LLM judge.")
    parser.add_argument("--delay", type=float, default=0.0, help="Generation: seconds to pause between questions.")
    args = parser.parse_args()

    setup_logging()
    items = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["items"]

    retrieval, abstention = evaluate_retrieval(items)
    if args.retrieval_only:
        generation = _previous_generation()
    else:
        subset = items if args.limit is None else [i for i in items if not _is_out_of_scope(i)][: args.limit]
        generation = evaluate_generation(subset, use_judge=not args.no_judge, delay=args.delay)

    card = build_scorecard(retrieval, abstention, generation)
    write_scorecard(card)
    print(render_markdown(card))
    print(f"Wrote {SCORECARD_JSON.relative_to(_ROOT)} and {SCORECARD_MD.relative_to(_ROOT)}")

    from backend.retrieval.vector_store import close_qdrant_client

    close_qdrant_client()


if __name__ == "__main__":
    main()
