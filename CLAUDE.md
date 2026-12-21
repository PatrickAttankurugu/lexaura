# LEXAURA: working notes for coding agents

LEXAURA answers compliance questions about African financial regulation (Nigeria, Ghana, Kenya,
South Africa, FATF) with cited, verified answers: hybrid retrieval, reranking, abstention, inline
citations, a claim-by-claim grounding check, and an evaluation scorecard with measured numbers.

## Layout

```
backend/
  main.py              FastAPI routes only: validation, rate limits, cache, SSE framing, health
  pipeline.py          answer_events: the one generator that orders the stages for every entry point
  config.py            Settings (environment variables)
  models.py            API request and response models
  mcp_server.py        The same pipeline as MCP tools
  ingestion/           loader (PDF pages, OCR text) -> chunker (page + section) -> embedder -> pipeline
  retrieval/           bm25 (lexical index), retriever (dense + BM25 -> RRF -> rerank -> abstain),
                       reranker (cross-encoder), vector_store (Qdrant, embedded or server)
  generation/          prompts, llm_provider (Claude, Gemini, Ollama; daily cap), generator, citations, grounding
  uploads/             parsing (PDF, DOCX, text validation and extraction) and session (in-memory
                       per-visitor index implementing the retriever's SearchIndex protocol)
  data/                regulatory_sources.py (official documents), fallback_content.py (synthetic
                       summaries), pdfs/ (local copies of documents that block downloads)
frontend/index.html    The whole UI: one file, no build step, no dependencies
frontend/config.js     Optional API base URL (empty = same origin); written on Vercel builds
frontend/demo-data.json  Recorded real answers, replayed when no backend is reachable
eval/                  golden_set.json, scorecard.json, SCORECARD.md
scripts/               ingest.py, evaluate.py, record_demo.py, deploy.sh
tests/                 Unit and API tests; no model, network or Qdrant server needed
```

## Commands

```bash
python -m venv .venv && .venv/Scripts/activate          # or source .venv/bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-dev.txt

# Local run with embedded Qdrant (no Docker). .env needs QDRANT_PATH=.qdrant_local
python scripts/ingest.py                 # first run: about ten minutes on a laptop CPU
uvicorn backend.main:app --port 8000

pytest                                   # fast: models are faked in tests/conftest.py
ruff check backend scripts tests
python scripts/evaluate.py --retrieval-only   # ablation + abstention + cost estimate, no LLM calls
python scripts/evaluate.py --max-usd 3 --save-answers eval/runs/answers.jsonl   # generation eval on Claude (paid)
python scripts/evaluate.py --rescore eval/runs/answers.jsonl                    # re-score saved answers, no LLM calls
LLM_PROVIDER=ollama python scripts/evaluate.py --no-judge   # generation eval on a free local model
python scripts/record_demo.py                 # refresh frontend/demo-data.json (7 LLM calls)
python scripts/record_demo.py --scorecard-only   # refresh only its embedded scorecard (no LLM calls)
```

Embedded Qdrant allows one process at a time on `.qdrant_local`. Stop the server before running
`ingest.py`, `evaluate.py` or `record_demo.py`.

## Rules that must hold

1. **One pipeline.** REST, SSE, upload mode, MCP and the evaluation all drain
   `backend.pipeline.answer_events`; compare shares `retrieve_full` and `verify_answer`. Do not order
   the stages anywhere else: the scorecard must describe what users hit.
2. **Answers come from passages.** The prompt never tells the model what it "knows" and never
   contains real-looking example figures. Every factual sentence carries an `[n]` citation.
3. **Numbers are measured.** Nothing goes in the README or the UI as a metric unless
   `scripts/evaluate.py` produced it. If a result is unflattering, report it. `tests/test_docs.py`
   fails when the README and `eval/scorecard.json` disagree, so update both together, then run
   `python scripts/record_demo.py --scorecard-only`. A change to the scorer needs a fresh measurement:
   the generation section is carried over, with its date, until a paid run replaces it.
4. **Synthetic text is always labelled.** `provenance` is `official_document` or
   `synthetic_fallback` from ingestion through to the UI badge and the prompt.
5. **Failures are visible.** An LLM error becomes an extractive answer or a typed error event. It
   never becomes an empty answer. Abstention is a feature, not an error.
6. **Admin endpoints fail closed.** No `ADMIN_API_KEY` means `/api/ingest` is disabled.
7. **Tests stay model-free.** Pure logic is separated from model calls so CI runs without torch.
   Keep heavy imports (`sentence_transformers`, `google.genai`, `anthropic` clients) inside functions.
8. **The frontend stays one file** with no build step and no runtime dependencies.

## LLM

Claude (`LLM_PROVIDER=anthropic`, the default, model `ANTHROPIC_MODEL=claude-sonnet-5-5`), Google
Gemini (`LLM_PROVIDER=gemini`) or a local Ollama model (`LLM_PROVIDER=ollama`), all through
`backend/generation/llm_provider.py`. Secrets: `ANTHROPIC_API_KEY` (or `GOOGLE_API_KEY` for Gemini).
Every call is paid, so budget LLM calls: the retrieval evaluation and the test suite use none, and
`--max-usd` stops a generation run at a spend limit. The public demo is protected by a per-IP limit
on LLM endpoints (`RATE_LIMIT_LLM`) and a server-wide daily call cap (`LLM_DAILY_CAP`), both in
`backend/main.py` and `llm_provider.GuardedProvider`. Never put an API key in a tracked file.

## Deploy

Push to GitHub, then pull on the server and run `scripts/deploy.sh`. Never copy files to a server.
Full steps: `deploy/README.md`. `vercel.json` serves `frontend/` as a static site; the build writes
`LEXAURA_API_BASE` into `frontend/config.js`. Never hardcode a backend host (patrickaiafrica.com has
lapsed).

The page has three states, decided by `/health` in `connect()`:

1. **Full**: the API answers and has a model key. Everything is live.
2. **Live retrieval**: the API answers with `llm_configured: false`. Typed questions run live and
   come back extractive; the example questions replay `frontend/demo-data.json`.
3. **Recorded demo**: no API answers. Only the example questions work, all replayed.

Every replayed answer shows the date and model it was recorded with. `scripts/record_demo.py` stamps
each answer and never restamps one it kept, so the label stays true when the recorder runs without a
key. After a paid generation run or a model change, re-record (`python scripts/record_demo.py`, about
USD 0.10) so the examples match the model the scorecard was measured on. `frontend/og.png` shows four
scorecard figures: regenerate it when they change.

The product name is written LexAura in prose. The header wordmark is upper case by CSS only.

## Upload mode

`/api/sessions` endpoints. Files stay in process memory, are never cached or written to disk, and
go through the same `retrieve_full` and `answer_question` as the corpus (rule 1 still holds).

## Writing

No em dashes, no emojis, plain direct sentences, in code comments, UI copy and docs alike.
