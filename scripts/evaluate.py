"""LEXAURA evaluation harness.

Runs the full retrieval -> generation -> grounding pipeline over the golden set
(`eval/golden_set.json`) and scores it on four axes:

  * Retrieval quality  — recall@k and Mean Reciprocal Rank against expected sources
  * Groundedness       — the faithfulness layer's verified-claim score
  * Fact accuracy      — fraction of expected key facts present in the answer
  * Answer quality     — LLM-as-judge rating (Gemini), 1-5 normalized to 0-1

Writes `eval/scorecard.json` (machine-readable, served by /api/eval/scorecard)
and `eval/SCORECARD.md` (human-readable summary).

Run from the project root (requires Qdrant populated + GOOGLE_API_KEY):

    python scripts/evaluate.py                 # full set, with LLM judge
    python scripts/evaluate.py --limit 5        # quick smoke run
    python scripts/evaluate.py --no-judge       # skip the LLM judge axis
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from backend.config import settings  # noqa: E402
from backend.generation.generator import build_context  # noqa: E402
from backend.generation.grounding import verify_grounding  # noqa: E402
from backend.generation.llm_provider import get_provider  # noqa: E402
from backend.generation.prompts import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE  # noqa: E402
from backend.retrieval.retriever import retrieve  # noqa: E402
from backend.utils.logger import get_logger, setup_logging  # noqa: E402

logger = get_logger("evaluate")

GOLDEN_PATH = _ROOT / "eval" / "golden_set.json"
SCORECARD_JSON = _ROOT / "eval" / "scorecard.json"
SCORECARD_MD = _ROOT / "eval" / "SCORECARD.md"

JUDGE_PROMPT = """You are evaluating the quality of a regulatory-compliance answer.

QUESTION: {question}

EXPECTED KEY FACTS (the answer should cover these): {facts}

ANSWER:
{answer}

Rate the answer's overall quality on a scale of 1 to 5, where:
1 = wrong or irrelevant
2 = partially relevant but missing most key facts
3 = relevant and covers some key facts
4 = accurate and covers most key facts with citations
5 = excellent: accurate, well-cited, covers all key facts, professional

Respond with ONLY a single integer from 1 to 5."""


def _matches_any(title: str, keywords: list[str]) -> bool:
    t = title.lower()
    return any(kw.lower() in t for kw in keywords)


def _retrieval_metrics(sources: list[dict], expected_keywords: list[str]) -> tuple[float, float]:
    """Return (recall@k, reciprocal_rank) for the retrieved sources."""
    recall = 0.0
    rr = 0.0
    for rank, src in enumerate(sources, start=1):
        if _matches_any(src.get("source_title", ""), expected_keywords):
            recall = 1.0
            rr = 1.0 / rank
            break
    return recall, rr


def _normalize(text: str) -> str:
    """Lowercase and strip thousands separators so '5,000,000' matches '5000000'."""
    return text.lower().replace(",", "")


def _fact_accuracy(answer: str, facts: list[str]) -> float:
    if not facts:
        return 1.0
    a = _normalize(answer)
    hits = sum(1 for f in facts if _normalize(f) in a)
    return hits / len(facts)


def _is_rate_limit(err: Exception) -> bool:
    msg = str(err).lower()
    return "429" in msg or "resource_exhausted" in msg or "quota" in msg or "rate" in msg


def _call_with_retry(fn, *args, attempts: int = 4, backoff: float = 20.0):
    """Call an LLM function, backing off on rate-limit errors so a transient 429
    doesn't zero out an evaluation item."""
    for i in range(attempts):
        try:
            return fn(*args)
        except Exception as e:  # noqa: BLE001
            if _is_rate_limit(e) and i < attempts - 1:
                wait = backoff * (i + 1)
                logger.info("rate_limited_backing_off", wait_s=wait, attempt=i + 1)
                time.sleep(wait)
                continue
            raise


def _generate(question: str, sources: list[dict], jurisdiction: str) -> str:
    context = build_context(sources)
    prompt = USER_PROMPT_TEMPLATE.format(
        question=question, jurisdiction=jurisdiction, context=context
    )
    return _call_with_retry(get_provider().generate, SYSTEM_PROMPT, prompt)


def _judge(question: str, answer: str, facts: list[str]) -> float | None:
    """LLM-as-judge quality rating, normalized to 0-1. None if it can't be parsed."""
    try:
        prompt = JUDGE_PROMPT.format(question=question, facts="; ".join(facts), answer=answer)
        raw = _call_with_retry(get_provider().generate, "You are a strict evaluation judge.", prompt).strip()
        for ch in raw:
            if ch.isdigit():
                score = int(ch)
                if 1 <= score <= 5:
                    return (score - 1) / 4.0
        return None
    except Exception as e:
        logger.error("judge_failed", error=str(e))
        return None


def evaluate(limit: int | None = None, use_judge: bool = True, delay: float = 0.0) -> dict:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    items = golden["items"]
    if limit:
        items = items[:limit]

    per_item = []
    for item in items:
        sources = retrieve(item["question"], item.get("jurisdiction", "all"), top_k=settings.top_k)
        recall, rr = _retrieval_metrics(sources, item["expected_source_keywords"])

        # Generation can fail on transient rate limits; degrade gracefully so one
        # failure doesn't abort the whole evaluation run.
        try:
            answer = _generate(item["question"], sources, item.get("jurisdiction", "all"))
        except Exception as e:
            logger.error("generation_failed", id=item["id"], error=str(e))
            answer = ""
        grounding = verify_grounding(answer, sources)
        fact_acc = _fact_accuracy(answer, item.get("expected_facts", []))
        judge = _judge(item["question"], answer, item.get("expected_facts", [])) if (use_judge and answer) else None

        if delay:
            time.sleep(delay)

        row = {
            "id": item["id"],
            "question": item["question"],
            "jurisdiction": item.get("jurisdiction", "all"),
            "category": item.get("category", ""),
            "recall_at_k": recall,
            "reciprocal_rank": round(rr, 3),
            "groundedness": grounding["score"],
            "fact_accuracy": round(fact_acc, 3),
            "judge_quality": round(judge, 3) if judge is not None else None,
            "sources_returned": len(sources),
        }
        per_item.append(row)
        logger.info("evaluated", **{k: row[k] for k in ("id", "recall_at_k", "groundedness", "fact_accuracy")})

    def _avg(key: str) -> float:
        vals = [r[key] for r in per_item if r[key] is not None]
        return round(sum(vals) / len(vals), 3) if vals else 0.0

    summary = {
        "recall_at_k": _avg("recall_at_k"),
        "mrr": _avg("reciprocal_rank"),
        "groundedness": _avg("groundedness"),
        "fact_accuracy": _avg("fact_accuracy"),
        "judge_quality": _avg("judge_quality") if use_judge else None,
    }

    scorecard = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": settings.llm_model,
        "embedding_model": settings.embedding_model,
        "reranker_model": settings.reranker_model if settings.rerank_enabled else None,
        "top_k": settings.top_k,
        "num_questions": len(per_item),
        "judge_enabled": use_judge,
        "summary": summary,
        "items": per_item,
    }
    return scorecard


def write_scorecard(scorecard: dict) -> None:
    SCORECARD_JSON.parent.mkdir(parents=True, exist_ok=True)
    SCORECARD_JSON.write_text(json.dumps(scorecard, indent=2), encoding="utf-8")

    s = scorecard["summary"]
    lines = [
        "# LEXAURA Evaluation Scorecard",
        "",
        f"_Generated: {scorecard['generated_at']}_  ",
        f"_Model: {scorecard['model']} · Embeddings: {scorecard['embedding_model']} · "
        f"Reranker: {scorecard['reranker_model'] or 'disabled'} · top_k={scorecard['top_k']}_  ",
        f"_Questions: {scorecard['num_questions']}_",
        "",
        "## Summary",
        "",
        "| Metric | Score |",
        "|---|---|",
        f"| Retrieval Recall@{scorecard['top_k']} | {s['recall_at_k']:.1%} |",
        f"| Mean Reciprocal Rank | {s['mrr']:.3f} |",
        f"| Groundedness (verified claims) | {s['groundedness']:.1%} |",
        f"| Fact accuracy | {s['fact_accuracy']:.1%} |",
    ]
    if s["judge_quality"] is not None:
        lines.append(f"| LLM-judge answer quality | {s['judge_quality']:.1%} |")
    lines += [
        "",
        "## Per-question results",
        "",
        "| ID | Jurisdiction | Recall | RR | Grounded | Facts | Judge |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in scorecard["items"]:
        judge = f"{r['judge_quality']:.2f}" if r["judge_quality"] is not None else "—"
        lines.append(
            f"| {r['id']} | {r['jurisdiction']} | {r['recall_at_k']:.0f} | "
            f"{r['reciprocal_rank']:.2f} | {r['groundedness']:.2f} | "
            f"{r['fact_accuracy']:.2f} | {judge} |"
        )
    SCORECARD_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the LEXAURA evaluation harness.")
    parser.add_argument("--limit", type=int, default=None, help="Evaluate only the first N questions.")
    parser.add_argument("--no-judge", action="store_true", help="Skip the LLM-as-judge quality axis.")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds to pause between questions (helps with API rate limits).")
    args = parser.parse_args()

    setup_logging()
    logger.info("evaluation_started", limit=args.limit, judge=not args.no_judge)
    scorecard = evaluate(limit=args.limit, use_judge=not args.no_judge, delay=args.delay)
    write_scorecard(scorecard)

    s = scorecard["summary"]
    print("\n=== LEXAURA Scorecard ===")
    print(f"Questions:        {scorecard['num_questions']}")
    print(f"Recall@{scorecard['top_k']}:        {s['recall_at_k']:.1%}")
    print(f"MRR:              {s['mrr']:.3f}")
    print(f"Groundedness:     {s['groundedness']:.1%}")
    print(f"Fact accuracy:    {s['fact_accuracy']:.1%}")
    if s["judge_quality"] is not None:
        print(f"Judge quality:    {s['judge_quality']:.1%}")
    print(f"\nWrote {SCORECARD_JSON.relative_to(_ROOT)} and {SCORECARD_MD.relative_to(_ROOT)}")


if __name__ == "__main__":
    main()
