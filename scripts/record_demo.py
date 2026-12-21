"""Record real pipeline runs for the frontend's offline demo mode.

When the static frontend cannot reach a backend it replays these recordings, so
a visitor always sees real answers with their sources, claim checks and
retrieval traces. Nothing here is hand-written: every response is produced by
the same pipeline the API serves.

Writes ``frontend/demo-data.json``. Each answered question spends one LLM call
(seven in total with the comparison), about USD 0.10 on claude-sonnet-5-5.

    python scripts/record_demo.py
    python scripts/record_demo.py --scorecard-only   # refresh only the embedded scorecard, no LLM calls
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from backend import __version__  # noqa: E402
from backend.generation.llm_provider import active_model_name  # noqa: E402
from backend.utils.logger import get_logger, setup_logging  # noqa: E402

logger = get_logger("record_demo")

OUT_PATH = _ROOT / "frontend" / "demo-data.json"
SCORECARD_PATH = _ROOT / "eval" / "scorecard.json"

# Keep in step with EXAMPLES in frontend/index.html.
QUESTIONS = [
    ("PEP due diligence, Nigeria", "What enhanced due diligence measures apply to Politically Exposed Persons in Nigeria?", "nigeria"),
    ("Suspicious transaction reports, Ghana", "When must an accountable institution file a suspicious transaction report in Ghana?", "ghana"),
    ("FATF Recommendation 10", "What does FATF Recommendation 10 require for customer due diligence?", "international"),
    ("Reporting institutions, Kenya", "What are the obligations of a reporting institution under POCAMLA in Kenya?", "kenya"),
    ("Beneficial ownership", "How does FATF define a beneficial owner of a legal person?", "international"),
    ("Risk programme, South Africa", "What must a Risk Management and Compliance Programme contain under the FIC Act?", "south_africa"),
    ("Out of scope: corporate tax", "What is the corporate income tax rate for companies in Nigeria?", "nigeria"),
]
COMPARE = ("Suspicious transaction reporting obligations", ["nigeria", "ghana"])


async def _record_compare(topic: str, jurisdictions: list[str]) -> dict | None:
    from backend.generation.generator import classify_risk, generate_comparison
    from backend.pipeline import format_source, verify_answer
    from backend.retrieval.retriever import aretrieve_full

    retrievals = await asyncio.gather(*(aretrieve_full(topic, j, 3) for j in jurisdictions))
    by_jurisdiction = {j: ([] if r.abstain else r.sources) for j, r in zip(jurisdictions, retrievals)}
    flat = [s for sources in by_jurisdiction.values() for s in sources]
    try:
        generated = await generate_comparison(topic, by_jurisdiction)
    except Exception as e:  # noqa: BLE001
        logger.warning("compare_not_recorded", error=str(e)[:200])
        return None
    verification = await asyncio.to_thread(verify_answer, topic, generated.text, flat, "all")
    return {
        "topic": topic,
        "jurisdictions": jurisdictions,
        "response": {
            "synthesis": generated.text,
            "sources": [format_source(s) for s in flat],
            "grounding": verification["grounding"],
            "citations": verification["citations"],
            "risk_level": classify_risk(topic),
            "processing_time_ms": 0,
            "usage": {"model": active_model_name(), "input_tokens": generated.input_tokens, "output_tokens": generated.output_tokens},
        },
    }


def _stamped(entry: dict, recording: dict) -> dict:
    """A kept recording with its own date, model and version filled in.

    Older files carried one date and one model for the whole recording. A kept
    answer must go on saying when and by which model it was written, whatever
    the run that kept it was configured with.
    """
    health = recording.get("health") or {}
    usage = (entry.get("response") or {}).get("usage") or {}
    return {
        **entry,
        "recorded_at": entry.get("recorded_at") or recording.get("recorded_at"),
        "model": entry.get("model") or usage.get("model"),
        "version": entry.get("version") or health.get("version"),
    }


def summarise_recordings(queries: list[dict]) -> dict:
    """File-level date, model and version, taken from the generated answers only.

    The page shows these beside every replayed answer, so they describe the
    answers in the file and never the settings of the run that wrote it.
    """
    generated = [q for q in queries if q["response"].get("answer_mode") == "generated"]
    dates = sorted({q["recorded_at"] for q in generated if q.get("recorded_at")})
    models = sorted({q["model"] for q in generated if q.get("model")})
    versions = sorted({q["version"] for q in generated if q.get("version")})
    return {
        "recorded_at": dates[0] if dates else None,
        "recorded_until": dates[-1] if dates else None,
        "models": models,
        "versions": versions,
    }


def refresh_scorecard() -> None:
    """Copy the current scorecard into the recording. No model, no index, no cost."""
    data = json.loads(OUT_PATH.read_text(encoding="utf-8"))
    data["scorecard"] = json.loads(SCORECARD_PATH.read_text(encoding="utf-8"))
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"Refreshed the scorecard inside {OUT_PATH.relative_to(_ROOT)}; the recorded answers are unchanged.")


async def main() -> None:
    from backend.pipeline import answer_question
    from backend.retrieval.vector_store import close_qdrant_client, get_corpus_stats

    setup_logging()
    previous = json.loads(OUT_PATH.read_text(encoding="utf-8")) if OUT_PATH.exists() else {}
    previous_by_question = {q["question"]: q for q in previous.get("queries", [])}

    now = datetime.now(UTC).isoformat()
    queries = []
    for label, question, jurisdiction in QUESTIONS:
        result = await answer_question(question, jurisdiction, 5, include_trace=True)
        if result["answer_mode"] == "extractive" and question in previous_by_question:
            # The LLM was unavailable for this one: keep the earlier real recording,
            # with the date and model it was actually recorded with.
            logger.warning("kept_previous_recording", question=question[:60])
            queries.append(_stamped(previous_by_question[question], previous))
            continue
        queries.append({
            "label": label, "question": question, "jurisdiction": jurisdiction,
            "recorded_at": now, "model": (result.get("usage") or {}).get("model"), "version": __version__,
            "response": result,
        })
        logger.info("recorded", question=question[:60], mode=result["answer_mode"])

    compare = await _record_compare(*COMPARE)
    corpus = get_corpus_stats()
    data = {
        **summarise_recordings(queries),
        "health": {
            "documents_indexed": corpus["documents"],
            "chunks_indexed": corpus["chunks"],
        },
        "corpus": corpus,
        "scorecard": json.loads(SCORECARD_PATH.read_text(encoding="utf-8")) if SCORECARD_PATH.exists() else None,
        "queries": queries,
        "compare": [compare] if compare else previous.get("compare", []),
    }
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    close_qdrant_client()
    modes = [q["response"]["answer_mode"] for q in queries]
    print(f"Wrote {OUT_PATH.relative_to(_ROOT)}: {len(queries)} questions {modes}, compare recorded: {bool(compare)}")


if __name__ == "__main__":
    if "--scorecard-only" in sys.argv:
        refresh_scorecard()
    else:
        asyncio.run(main())
