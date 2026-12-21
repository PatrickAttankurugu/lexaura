"""The recorded demo must say when, and by which model, each answer was written.

The page shows that date and model beside every replayed answer. A run of the
recorder without a model key keeps the earlier answers, and must not restamp
them with today's date or the currently configured model.
"""

import json
import re
from pathlib import Path

from scripts.record_demo import QUESTIONS, _stamped, summarise_recordings

ROOT = Path(__file__).resolve().parent.parent
DEMO = json.loads((ROOT / "frontend" / "demo-data.json").read_text(encoding="utf-8"))
PAGE = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")


def _entry(mode="generated", **extra):
    return {"question": "q", "response": {"answer_mode": mode, "usage": {"model": "model-a"}}, **extra}


def test_a_kept_answer_keeps_the_date_and_model_it_was_recorded_with():
    old_file = {"recorded_at": "2026-11-22T00:00:00+00:00", "health": {"model": "model-b", "version": "3.0.0"}}
    kept = _stamped(_entry(), old_file)
    assert kept["recorded_at"] == "2026-11-22T00:00:00+00:00"
    assert kept["model"] == "model-a"  # the model that answered, not the one the file named
    assert kept["version"] == "3.0.0"


def test_an_answer_with_its_own_stamp_is_not_overwritten():
    entry = _entry(recorded_at="2026-12-01T00:00:00+00:00", model="model-c", version="4.0.0")
    assert _stamped(entry, {"recorded_at": "2026-11-22T00:00:00+00:00", "health": {"version": "3.0.0"}}) == entry


def test_the_summary_describes_generated_answers_only():
    queries = [
        _entry(recorded_at="2026-11-22T00:00:00+00:00", model="model-a", version="3.0.0"),
        _entry(recorded_at="2026-12-21T00:00:00+00:00", model="model-b", version="4.1.0"),
        _entry(mode="abstained", recorded_at="2026-12-25T00:00:00+00:00", model=None, version="4.1.0"),
    ]
    summary = summarise_recordings(queries)
    assert summary["recorded_at"] == "2026-11-22T00:00:00+00:00"
    assert summary["recorded_until"] == "2026-12-21T00:00:00+00:00"
    assert summary["models"] == ["model-a", "model-b"]
    assert summary["versions"] == ["3.0.0", "4.1.0"]


def test_the_committed_recording_is_stamped_and_consistent():
    generated = [q for q in DEMO["queries"] if q["response"]["answer_mode"] == "generated"]
    assert generated, "the recording holds no generated answers"
    for q in generated:
        assert q["recorded_at"] and q["model"], q["question"]
        assert q["model"] == q["response"]["usage"]["model"]
    assert DEMO["models"] == sorted({q["model"] for q in generated})
    assert DEMO["scorecard"] == json.loads((ROOT / "eval" / "scorecard.json").read_text(encoding="utf-8"))


def test_the_page_examples_are_the_recorded_questions():
    on_page = re.findall(r"\{ label: '([^']+)', q: '([^']+)', j: '([a-z_]+)'", PAGE)
    assert on_page == [tuple(q) for q in QUESTIONS]
    assert [q["question"] for q in DEMO["queries"]] == [q[1] for q in QUESTIONS]
