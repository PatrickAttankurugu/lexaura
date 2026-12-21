# LexAura

Question answering over African financial regulation. Every factual sentence cites a numbered
passage, each claim is checked against the passage it cites, and the system declines when the corpus
does not cover the question. The evaluation is published in full, including where the system fails.

[![CI](https://github.com/PatrickAttankurugu/lexaura/actions/workflows/ci.yml/badge.svg)](https://github.com/PatrickAttankurugu/lexaura/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**[Live demo](https://lexaura.patrickattankurugu.com)** · **[Case study](https://patrickattankurugu.com/projects/lexaura)** · **[Full scorecard](eval/SCORECARD.md)**

[![LexAura: answers on African financial regulation, checked against the source](frontend/og.png)](https://lexaura.patrickattankurugu.com)

Corpus: 36 documents (23 official instruments, 13 hand-written summaries labelled as synthetic),
5,946 passages, covering Nigeria, Ghana, Kenya, South Africa and the FATF standards.

**What the live demo is.** Retrieval, reranking, the relevance gate and upload mode run live against
a hosted API. That server has no model key, so the seven example questions replay full answers
recorded from the pipeline, each labelled with the date and the model that wrote it, and a question
you type comes back as the passages found, quoted and not summarised. The hosted index holds 35 of
the 36 documents (a Central Bank of Kenya guidance note is missing from it); every number below was
measured locally on all 36. To get generated answers to your own questions, run it locally with a
model key (see [Run it](#run-it)).

## Results in one table

Measured by `scripts/evaluate.py` on a golden set of 62 questions: 30 core, 16 hard (multi-hop,
negation, paraphrase) and 16 that should be declined. Full tables: [`eval/SCORECARD.md`](eval/SCORECARD.md).

| What was measured | Result | On |
|---|---|---|
| A top-5 passage is from the right instrument and holds the expected fact, core set | 100.0% (89% to 100%) | 30 questions |
| The same, with the synthetic summaries excluded | 76.7% (59% to 88%) | 30 questions |
| The same, hard set | 50.0% (28% to 72%) | 16 questions |
| Groundedness: weighted share of answer claims the passages support | 82.8% | 39 answers |
| Citation precision: the cited passage supports the claim | 80.8% | 39 answers |
| Answers citing a passage number that does not exist | 0 of 39 | 39 answers |
| Questions that should be declined, declined | 15 of 16 | gate 8, model 7 |
| Answerable questions wrongly declined | 7 of 46 | 6 by the model, 1 by the gate |

Ranges are 95% Wilson intervals. Retrieval rows were measured on 19 December 2026 and involve no
model, so they reproduce exactly. Generation rows are one run on `claude-sonnet-5-5` on 16 December
2026 (USD 0.99, 92 calls); they have not been re-run since and were scored by the harness as it was
that day.

Three things these numbers say:

1. **The core set flatters the system.** Seven of its 30 questions only find their passage in the
   hand-written summaries. On official text alone the core result is 76.7%, and that is the number to trust.
2. **The hard set is where the work is.** Half the hard questions do not get a passage with the
   expected fact into the top 5. Multi-hop (3 of 8) and paraphrase (0 of 2) are the failures;
   negation is fine (5 of 6).
3. **About one claim in five is not fully supported**, by the system's own check. That check is
   similarity plus a literal figure match, so it is a lower bar than entailment (see
   [Limits](#limits-and-what-comes-next)).

## How it works

```
question
   |
   +--> dense retrieval (all-MiniLM-L6-v2, Qdrant) -----+
   |                                                    +--> Reciprocal Rank Fusion
   +--> BM25 with regulatory synonym expansion ---------+            |
                                                                     v
                                                cross-encoder rerank (ms-marco-MiniLM-L-6-v2)
                                                                     |
                                          best passage below 0.3? --> decline, no model call
                                                                     |
                                          Claude answers from numbered passages, citing [n]
                                          (model unavailable --> quote the passages, say so)
                                                                     |
                                          claim check: semantic support + literal figure check
                                          --> groundedness, citation precision, confidence
```

| Problem | What the system does |
|---|---|
| Embeddings miss exact terms (section numbers, acronyms, amounts) | A BM25 index searches the whole corpus beside dense retrieval; the two ranked lists are fused by rank |
| First-stage ranking is rough | A cross-encoder rereads the 20 best fused candidates |
| The model answers what the corpus cannot support | A relevance gate declines before any model call, and the prompt tells the model to say what the passages do not cover |
| A fluent answer can carry a wrong figure | Every amount, time limit and section number in a claim must appear literally in the retrieved text, or the claim is marked partial |
| The model is rate limited or down | The answer falls back to quoted passages and is labelled extractive |
| A team wants answers over its own documents | Upload mode: PDF, DOCX or text into a private in-memory session, through the same pipeline |

**One pipeline.** `backend/pipeline.py` has one generator, `answer_events`, that orders the stages.
The REST endpoint, the streaming endpoint, upload mode, the MCP server and the evaluation harness
all drain it, and a test asserts that a streamed answer and a REST answer are scored identically. The
scorecard therefore describes the code a visitor hits.

```
backend/
  pipeline.py      answer_events: retrieve -> gate -> generate -> verify
  main.py          FastAPI routes: validation, rate limits, cache, SSE framing, sessions, health
  retrieval/       bm25, retriever (SearchIndex, fusion, rerank, gate), reranker, vector_store
  generation/      prompts, llm_provider (Claude, Gemini, Ollama; daily cap), generator, citations, grounding
  uploads/         parsing (PDF, DOCX, text), session (in-memory per-visitor index)
  ingestion/       loader, structure-aware chunker, embedder
frontend/          index.html (the whole UI, no build step), config.js, demo-data.json
eval/              golden_set.json, scorecard.json, SCORECARD.md
scripts/           ingest, evaluate, record_demo, deploy.sh
```

## What the evaluation found

### Retrieval

No model is involved, so this section costs nothing and is deterministic. Bold is what the app runs.

| Configuration | Core passage hit@5 | Core MRR | Hard passage hit@5 | Hard MRR | Multi-hop: all instruments in top 5 |
|---|---|---|---|---|---|
| Dense only | 96.7% | 0.862 | 31.2% | 0.193 | 87.5% |
| BM25 only | 93.3% | 0.840 | 31.2% | 0.203 | 12.5% |
| Hybrid (RRF) | 100.0% | 0.933 | 43.8% | 0.187 | 75.0% |
| Dense + rerank | 100.0% | 0.950 | 37.5% | 0.281 | 75.0% |
| **Hybrid + rerank** | 100.0% | 0.923 | 50.0% | 0.349 | 75.0% |
| Hybrid + rerank, official text only | 76.7% | 0.680 | 50.0% | 0.349 | 75.0% |

- On the core set every configuration is within one or two questions of the others. It cannot rank
  them. The hard set can: hybrid with reranking is the best of the five, and neither half alone gets
  past 31.2%.
- Dense retrieval is what finds the second instrument of a multi-hop question (87.5% against 12.5%
  for BM25). Fusion and reranking then lose one of the eight.
- With 16 hard questions, one question is 6.2 points. The intervals are wide and the ordering of
  neighbouring rows is not established.

### Abstention at the gate

| Question type | Count | Correct | Rate |
|---|---|---|---|
| Core, answerable (should pass) | 30 | 30 | 100.0% |
| Hard, answerable (should pass) | 16 | 15 | 93.8% |
| Out of scope (should decline) | 8 | 7 | 87.5% |
| On topic but not in the corpus (the generator is expected to decline) | 8 | 1 declined at the gate | 12.5% |

The threshold (0.3 on the best reranked passage) was chosen on the core set, so the core rate is an
upper bound. The gate cannot catch on-topic questions the corpus does not answer: those score 0.38
to 0.88 because passages on the same topic exist. Claude declined 6 of the remaining 7 from the
passages. One out-of-scope question (a South African tourist visa) scores 0.918 and gets through,
matched to customer identification documents.

### Generation (one run, 16 December 2026)

| Metric | All | Core (29 answered) | Hard (10 answered) |
|---|---|---|---|
| Groundedness | 82.8% | 82.1% | 84.6% |
| Citation precision | 80.8% | 79.1% | 85.6% |
| Expected facts present in the answer | 92.7% | 95.4% | 85.0% |
| Claims fully supported | 78.3% | | |
| Claims carrying a citation | 87.7% | | |
| LLM judge rating (same model as the generator, a soft signal) | 71.2% | | |

The model declined 5 of the 8 multi-hop questions, which matches the retrieval result: when one of
the two instruments is missing from the top 5, it says the passages do not cover the question. Mean
end-to-end latency was 13.0 s on a laptop CPU with little free memory; the reranker accounts for
about one second of that and the model for most of the rest.

## What I tried, and what it changed

Measured on 19 December 2026 against the hard set. Each row is reproducible with the command shown,
except the last, which was a prototype that was not merged.

| Change | Hard passage hit@5 | Kept? |
|---|---|---|
| Baseline as published on 16 December | 37.5% (6 of 16) | |
| Fix the scorer: collapse whitespace before matching a fact | 50.0% (8 of 16) | Yes |
| Wider first stage: `FETCH_K=60` | 50.0%, multi-hop coverage falls from 6 of 8 to 4 of 8 | No |
| Larger rerank pool: `RERANK_POOL=40` | 56.2% (9 of 16): one question, at twice the rerank time | No |
| Both: `FETCH_K=100 RERANK_POOL=60` | 50.0%, multi-hop coverage 3 of 8 | No |
| Split two-part questions and retrieve per part or per jurisdiction (prototype) | 50.0%: gains two multi-hop questions, loses two | No |

- **The scorer was wrong, not only the system.** Expected facts were compared as raw strings, and PDF
  text breaks lines mid-sentence. One hard question had no reachable gold passage at all, so it could
  never score. The fix is a measurement change, not a system change: two questions that were always
  being answered are now counted. A test covers it.
- **More candidates do not help.** The right passage is usually already in the pool. Widening the
  first stage pushes the second instrument of a multi-hop question out of the top 5.
- **Rule-based decomposition is not enough.** Splitting "what does A require, and what does B say"
  into two retrievals fixed two questions. Filtering by jurisdiction for cross-country comparisons
  lost two others: the filtered retrievals no longer returned both Acts. The gain and the loss
  cancel on 16 questions, so it stayed out.

To repeat any row: `FETCH_K=60 RERANK_POOL=40 python scripts/evaluate.py --retrieval-only`.

## Run it

```bash
git clone https://github.com/PatrickAttankurugu/lexaura.git && cd lexaura
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-dev.txt
cp .env.example .env                                   # QDRANT_PATH=.qdrant_local runs Qdrant embedded, no Docker
python scripts/ingest.py                               # about ten minutes on a laptop CPU, once
uvicorn backend.main:app --port 8000                   # http://localhost:8000
```

Without `ANTHROPIC_API_KEY` answers are extractive (quoted passages). `LLM_PROVIDER=gemini` with
`GOOGLE_API_KEY` uses Gemini; `LLM_PROVIDER=ollama` uses a local model at no cost.
`requirements.lock` lists the exact versions the scorecard was measured with.

```bash
pytest                                                 # 250 tests pass, 10 integration tests skip without a live server
ruff check backend scripts tests
python scripts/evaluate.py --retrieval-only            # retrieval and gate sections: free, deterministic
python scripts/evaluate.py --max-usd 2 --save-answers eval/runs/answers.jsonl   # generation run on Claude, about USD 1
python scripts/evaluate.py --rescore eval/runs/answers.jsonl                    # re-score saved answers, no model calls
```

The tests replace the embedding model and the cross-encoder with deterministic fakes, and the
scoring logic is in pure functions, so CI runs without torch in under a minute.
`--save-answers` keeps every answer with the passages it was given, so a change to the claim check
can be re-measured without paying for the model again.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/query` | Answer with citations, claim check, timings and token usage |
| `POST` | `/api/query/stream` | The same pipeline over server-sent events |
| `POST` | `/api/compare` | Compare one topic across two to five jurisdictions |
| `POST` | `/api/sessions` | Start an upload session |
| `POST` | `/api/sessions/{id}/documents` | Upload one file (raw body, `filename` query parameter) |
| `POST` | `/api/sessions/{id}/query` | Answer from the session's documents |
| `GET`, `DELETE` | `/api/sessions/{id}` | Inspect or drop a session |
| `GET` | `/api/documents` | The indexed corpus |
| `GET` | `/api/eval/scorecard` | The latest scorecard |
| `POST` | `/api/ingest` | Re-run ingestion (needs `X-API-Key`; disabled without an admin key) |
| `GET` | `/health` | Status, corpus size, model and pipeline settings |

The same pipeline is exposed as an MCP server (`fastmcp run backend/mcp_server.py`) with
`query_regulations`, `search_passages`, `list_documents` and `health_check`.

**Upload mode.** Accepted: `.pdf`, `.docx`, `.txt`, `.md`; the file's own bytes must match its
extension. Limits: 5 MB per file, 5 files and 2,500 passages per session, 300 pages per PDF, 40 live
sessions, one hour idle expiry. Files are held in process memory only: never written to disk, never
put in Qdrant or the answer cache, never shared between sessions. DOCX parsing refuses DTDs and caps
decompressed size.

**Spend protection.** Endpoints that can call the model carry a per-IP limit (`RATE_LIMIT_LLM`,
default 10 a minute and 100 a day). A server-wide cap (`LLM_DAILY_CAP`, default 500 calls per UTC
day) stops model calls once reached: answers fall back to quoted passages with a notice. Cached
answers and abstentions make no model call.

**Deploy.** One small Linux VM with Docker Compose and nginx: [`deploy/README.md`](deploy/README.md).

## Limits and what comes next

- **The claim check is similarity, not entailment.** A claim that reverses a source sentence can
  still pass. The figure check closes the highest-stakes part of that gap. An NLI model is the next
  step, and `--save-answers` exists so that change can be measured on the same answers.
- **Groundedness is the system grading itself.** The 82.8% comes from the same claim check the
  product ships. It has not been compared with human labels, so it measures consistency with the
  check, not truth. Labelling a sample of claims by hand would say how far to trust it.
- **The synthetic summaries should go.** They fill gaps in the corpus, are labelled from ingestion
  to the UI, and can be switched off (`INCLUDE_SYNTHETIC=false`). At least one states enforcement
  actions as fact with no source. The honest fix is to replace them with the official instruments
  they stand in for.
- **Multi-hop needs real decomposition.** The rule-based prototype broke even. The next attempt is
  a model-written plan (one sub-question per instrument) with the rerank run per sub-question.
- **Paraphrase needs a better embedding model.** Both paraphrase questions fail at the first stage.
  The ablation is the baseline for testing a replacement for `all-MiniLM-L6-v2`.
- **The golden set is small.** 62 questions from one author and one generation run. The gate
  threshold was tuned on the core set. A held-out set written by someone else would be worth more
  than any further tuning.
- **Passage labels are coarse.** A hit is a title keyword plus a fact string. Passage-level labels
  would make recall exact.
- **Upload sessions live in one process**, so more than one worker would need a shared store.

## Corpus

FATF Recommendations and four FATF guidance papers; Nigeria's Money Laundering (Prevention and
Prohibition) Act 2022, BOFIA 2020 and three CBN instruments; Ghana's Act 1044 with Bank of Ghana and
SEC guidelines; Kenya's POCAMLA, a CBK guidance note and the 2022 ESAAMLG mutual evaluation; South
Africa's FIC Act with FIC and SARB guidance. Full list: `backend/data/regulatory_sources.py`.
Thirteen summaries are tagged `synthetic_fallback` and badged in the UI. This is a research aid, not
legal advice, and the corpus is a snapshot.

## Licence

The code is released under the [MIT licence](LICENSE). The regulatory documents in
`backend/data/pdfs/` are public instruments that belong to the bodies that issued them and are
included only so the corpus can be rebuilt.

Built by [Patrick Attankurugu](https://patrickattankurugu.com).
