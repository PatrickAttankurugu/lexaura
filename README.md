# LEXAURA

Grounded answers on African financial regulation, checked against the source.

LEXAURA is a retrieval-augmented question answering system over Acts, central bank regulations and
FATF guidance for Nigeria, Ghana, Kenya, South Africa and the FATF standards. Every factual sentence
in an answer cites a numbered passage. After the answer is written, each claim is checked against
the passage it cites. When the corpus does not cover a question, the system declines. Visitors can
also upload their own documents and get the same cited, checked answers over them.

[![CI](https://github.com/PatrickAttankurugu/lexaura/actions/workflows/ci.yml/badge.svg)](https://github.com/PatrickAttankurugu/lexaura/actions/workflows/ci.yml)

Status: the backend is not deployed at the moment. `deploy/README.md` has the steps. The static
frontend replays recorded real answers when no backend is reachable.

## What it does

| Problem | What LEXAURA does |
|---|---|
| The embedding model misses exact terms (section numbers, acronyms, amounts) | A BM25 index searches the whole corpus alongside dense retrieval; the two ranked lists are merged with Reciprocal Rank Fusion |
| First-stage ranking is rough | A cross-encoder rereads the shortlist and scores relevance directly |
| The model answers questions the corpus cannot support | A relevance gate declines when even the best passage scores low, and the prompt tells the model to say what the passages do not cover |
| Claims cannot be traced | Every factual sentence carries an inline `[n]` citation to a passage with its page and section |
| A fluent answer can contain a wrong figure | Each claim is checked for semantic support and for whether every amount, time limit and section number literally appears in the retrieved text |
| "It works" is not evidence | A golden question set, a retrieval ablation, abstention rates and a generation harness, published in the app |
| The LLM is rate limited or down | The answer falls back to quoting the best passages, labelled as such |
| A client wants answers over its own documents | Upload mode: PDF, DOCX or text into a private in-memory session index, through the same pipeline |

## Architecture

```
question
   |
   +--> dense retrieval (all-MiniLM-L6-v2) ---------+
   |                                                +--> Reciprocal Rank Fusion
   +--> BM25 with regulatory synonym expansion -----+            |
                                                                 v
                                            cross-encoder rerank (ms-marco-MiniLM-L-6-v2)
                                                                 |
                                      best passage below threshold? --> decline, no LLM call
                                                                 |
                                      LLM answers from numbered passages, citing [n]
                                      (Gemini, or a local Ollama model; unavailable --> quote passages)
                                                                 |
                                      claim check: semantic support + figure check
                                      --> groundedness, citation precision, confidence
```

Two indexes implement the same `SearchIndex` interface: the regulatory corpus (Qdrant plus an
in-process BM25 index) and an upload session (in-memory vectors plus BM25). Fusion, reranking, the
gate, generation and the claim check are shared. One pipeline (`backend/pipeline.py`) serves the REST
endpoint, the streaming endpoint, comparison, upload mode, the MCP server and the evaluation harness,
so the scorecard describes the code a user hits.

```
backend/
  main.py          FastAPI routes: validation, rate limits, cache, SSE, sessions, health
  pipeline.py      the shared answer pipeline
  retrieval/       bm25, retriever (SearchIndex, fusion, rerank, gate), reranker, vector_store
  generation/      prompts, llm_provider (Gemini, Ollama), generator, citations, grounding
  uploads/         parsing (PDF, DOCX, text), session (in-memory per-visitor index)
  ingestion/       loader, structure-aware chunker, embedder
frontend/          index.html (the whole UI, no build step), config.js, demo-data.json
eval/              golden_set.json, scorecard.json, SCORECARD.md
scripts/           ingest, evaluate, record_demo, deploy.sh, write_frontend_config.mjs
deploy/README.md   deployment steps
```

## Scorecard

From `eval/SCORECARD.md`, produced by `python scripts/evaluate.py --estimate-cost` on 16 December 2026.
Corpus: 36 documents (23 official instruments, 13 synthetic summaries), 5,946 passages. Retrieval and gate numbers are measured; the generation numbers have not been
produced yet.

### Retrieval, core set (30 questions)

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | MRR | Official share | Latency |
|---|---|---|---|---|---|---|
| Dense only | 90.0% | 100.0% | 96.7% | 0.862 | 74.7% | 313 ms |
| BM25 only | 96.7% | 100.0% | 93.3% | 0.840 | 76.0% | 10 ms |
| Hybrid (RRF) | 93.3% | 100.0% | 100.0% | 0.933 | 74.7% | 278 ms |
| Dense + rerank | 93.3% | 100.0% | 100.0% | 0.950 | 71.3% | 2092 ms |
| **Hybrid + rerank** | 93.3% | 100.0% | 100.0% | 0.923 | 71.3% | 2651 ms |

### Retrieval, hard set (16 questions)

Multi-hop questions that need two instruments, negation and exception questions, and paraphrases
with little word overlap. Each was written by reading a passage first; every expected fact is copied
verbatim from it (the `authoring_note` on each item says which).

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | All instruments@5 (multi-hop) | MRR | Official share | Latency |
|---|---|---|---|---|---|---|---|
| Dense only | 68.8% | 100.0% | 31.2% | 87.5% | 0.193 | 92.5% | 420 ms |
| BM25 only | 75.0% | 100.0% | 25.0% | 12.5% | 0.172 | 91.3% | 14 ms |
| Hybrid (RRF) | 75.0% | 100.0% | 37.5% | 75.0% | 0.172 | 92.5% | 281 ms |
| Dense + rerank | 75.0% | 100.0% | 31.2% | 75.0% | 0.250 | 87.5% | 2602 ms |
| **Hybrid + rerank** | 62.5% | 100.0% | 37.5% | 75.0% | 0.255 | 91.3% | 2230 ms |

Production configuration by question type:

| Type | Questions | Passage hit@5 | MRR |
|---|---|---|---|
| multi_hop | 8 | 37.5% | 0.219 |
| negation | 6 | 50.0% | 0.389 |
| paraphrase | 2 | 0.0% | 0.000 |

### Abstention at the relevance gate

| Question type | Count | Correct behaviour | Rate |
|---|---|---|---|
| Core, answerable (should pass) | 30 | 30 passed | 100.0% |
| Hard, answerable (should pass) | 16 | 15 passed | 93.8% |
| Out of scope (should decline) | 8 | 7 declined | 87.5% |
| In-domain, not in corpus (decline expected from the generator) | 8 | 1 declined at the gate | 12.5% |

Threshold 0.3 on the best reranked passage, chosen on the core set, so the core rates are an upper bound.

### Generation

| Metric | Status |
|---|---|
| Faithfulness (groundedness, supported-claim share) | Not run yet: needs an LLM |
| Answer correctness (expected facts present, optional LLM judge) | Not run yet: needs an LLM |
| Citation accuracy (precision, coverage, invalid citations) | Not run yet: needs an LLM |
| Abstention by the generator on in-domain unanswerable questions | Not run yet: needs an LLM |

The harness is complete and runs with one command:

```bash
python scripts/evaluate.py --no-judge                        # Gemini, needs GOOGLE_API_KEY
LLM_PROVIDER=ollama python scripts/evaluate.py --no-judge    # a local model through Ollama, free
```

Estimated cost of one full run (53 LLM calls; questions the gate declines make none), from the mean token counts of the 6 answers recorded for the demo (1,541 in, 575 out) and Google's 2025 paid-tier list prices:

| Model | Without judge | With judge |
|---|---|---|
| `gemini-2.5-flash` | USD 0.10 | USD 0.11 |
| `gemini-2.5-flash-lite` | USD 0.02 | USD 0.02 |

The Gemini free tier costs nothing but caps requests per day, so a full run needs a paid key or several days.

A local run with `qwen3.5:4b` was attempted on the development laptop and failed to load the model
for lack of free memory, so no local numbers exist either.

### What the numbers show

- **The core set is saturated.** Every configuration finds an expected instrument in the top 5, and the
  last three rows are within one question of each other. These numbers match the 3.0 scorecard exactly,
  so the run is reproducible. Latency is higher than in 3.0 because this run shared a laptop with low
  free memory; treat it as relative.
- **The hard set separates the configurations, and the system does poorly on it.** Passage hit@5 drops
  from 100% to 37.5% in production. Dense retrieval is what makes multi-hop work: dense only finds every
  required instrument for 87.5% of multi-hop questions, BM25 only for 12.5%. Fusion and reranking do not
  improve on dense alone for multi-hop, which points to per-instrument retrieval (one query per
  sub-question) as the next change.
- **Paraphrase fails.** Neither paraphrase question retrieves a passage with the expected fact. One ("Can a
  crypto exchange skip collecting sender and recipient details for small transfers?") scores 0.013 at the
  cross-encoder and is wrongly declined by the gate: the only answerable question the gate rejects.
- **The gate cannot catch on-topic questions the corpus does not answer.** Of 8 such questions it
  declines 1; the others score 0.38 to 0.88 because the corpus holds passages on the same topic. Declining
  them depends on the generator following the prompt, which is exactly what the unrun generation eval
  would measure.
- **Out of scope stays at 7 of 8.** The South African tourist visa question still scores 0.918, matched to
  customer identification documents.

## Upload mode

`POST /api/sessions` returns a random session token. `POST /api/sessions/{id}/documents?filename=...`
takes one file as the raw request body. `POST /api/sessions/{id}/query` answers from that session only.
`DELETE /api/sessions/{id}` drops it.

- Accepted: `.pdf`, `.docx`, `.txt`, `.md`. The file's own bytes must match its extension.
- Limits (configurable): 5 MB per file, 5 files and 2,500 passages per session, 300 pages per PDF,
  40 live sessions, one hour idle expiry.
- Files are held in process memory only: never written to disk, never put in Qdrant or the answer
  cache, never shared between sessions. Scanned PDFs are rejected because uploads are not OCRed.
- DOCX parsing refuses DTDs and caps decompressed size, so a crafted archive cannot exhaust memory.

## Run it locally

```bash
git clone https://github.com/PatrickAttankurugu/lexaura.git && cd lexaura
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-dev.txt
cp .env.example .env                                   # QDRANT_PATH=.qdrant_local runs Qdrant embedded
python scripts/ingest.py                               # about ten minutes on a laptop CPU, once
uvicorn backend.main:app --port 8000                   # http://localhost:8000
```

Without `GOOGLE_API_KEY` (and with the default provider) answers are extractive. With
`LLM_PROVIDER=ollama` and Ollama running, answers are generated locally at no cost.

## Tests

```bash
pytest                       # 206 tests pass; 10 integration tests skip without a live server
ruff check backend scripts tests
```

The embedding model and cross-encoder are replaced with deterministic fakes, and scoring logic is in
pure functions, so CI (`.github/workflows/ci.yml`) runs without torch.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/query` | Answer with citations, claim check, timings and token usage |
| `POST` | `/api/query/stream` | The same over server-sent events |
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

## Deploy

Steps for one small Linux VM with Docker Compose and nginx, an optional Vercel frontend, and an
untested free single-container host: `deploy/README.md`. The frontend reads its API base from
`frontend/config.js`; no backend host is hardcoded.

## What I would change

- **Run the generation eval and publish it**, including the unflattering parts. It is the main gap
  in this scorecard.
- **Replace similarity with entailment in the claim check.** Semantic support is cosine similarity, so
  a claim that reverses a source sentence can still pass. A small NLI model would catch negation,
  which the hard set now probes.
- **Label passages by hand.** Retrieval targets are matched by document title plus an expected fact
  string, which is coarse. Passage-level labels would make recall@k exact.
- **Calibrate the gate on held-out questions.** The threshold was chosen on the core set, so its rates
  are an upper bound. The in-domain unanswerable questions show the gate cannot be the only defence.
- **Review the synthetic summaries.** Thirteen hand-written summaries fill gaps in the corpus. They are
  labelled everywhere, but at least one states recent enforcement actions as fact; those claims should
  be sourced or removed.
- **Persist nothing, but scale upload sessions.** Sessions live in one process, so more than one
  worker would need a shared store; that is a deliberate limit for a demo.
- **Use a judge from a different model family** than the generator, so the correctness rating is not a
  model grading itself.

## Corpus

FATF Recommendations and four FATF guidance papers; Nigeria's Money Laundering (Prevention and
Prohibition) Act 2022, BOFIA 2020 and three CBN instruments; Ghana's Act 1044 with Bank of Ghana and
SEC guidelines; Kenya's POCAMLA, a CBK guidance note and the 2022 ESAAMLG mutual evaluation; South
Africa's FIC Act with FIC and SARB guidance. Full list: `backend/data/regulatory_sources.py`. Thirteen
synthetic summaries are tagged `synthetic_fallback` and badged in the UI. This is a research aid,
not legal advice, and the corpus is a snapshot.

## Demo video

The 90-second shot list and voice-over are in `docs/demo-video-script.md`. The video is recorded
once the backend is deployed.

Built by Patrick Attankurugu.
