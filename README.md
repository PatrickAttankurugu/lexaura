# LEXAURA

**Grounded answers on African financial regulation, checked against the source.**

Ask a compliance question about Nigerian, Ghanaian, Kenyan or South African rules, or the FATF
standards. LEXAURA retrieves the relevant passages from Acts, central bank regulations and FATF
guidance, writes an answer in which every factual sentence cites a passage, and then verifies each
claim against the text it cited. If the corpus does not cover the question, it says so and does not
answer.

[![CI](https://github.com/PatrickAttankurugu/lexaura/actions/workflows/ci.yml/badge.svg)](https://github.com/PatrickAttankurugu/lexaura/actions/workflows/ci.yml)

Demo: <https://lexaura.vercel.app>. When no backend is reachable the site replays recorded real
answers, with their sources, claim checks and retrieval traces.

## Why this project exists

A retrieval-augmented answer about regulation can read as authoritative while stating a threshold
its sources never mention. For compliance work that is the failure that matters. LEXAURA is built
around detecting it:

| Problem | What LEXAURA does |
|---|---|
| The embedding model misses exact terms (section numbers, acronyms, amounts) | A BM25 index searches the whole corpus alongside the dense retriever. The two ranked lists are merged with Reciprocal Rank Fusion. |
| First-stage ranking is rough | A cross-encoder rereads the shortlist and scores relevance directly. |
| The model answers questions the corpus cannot support | A relevance gate declines when even the best passage scores low. |
| Claims cannot be traced to a source | Every factual sentence carries an inline `[n]` citation to a numbered passage, with page and section. |
| A fluent answer can contain a wrong figure | Each claim is checked two ways: semantic support, and a literal check that every amount, time limit and section number appears in the retrieved text. |
| "It works" is not evidence | A golden question set, a retrieval ablation, abstention accuracy and generation metrics, published in the app. |
| The LLM is rate limited or down | The answer degrades to quoting the best passages, and is labelled as such. It never returns a blank page. |

## Pipeline

```
question
   |
   +--> dense retrieval (all-MiniLM-L6-v2, Qdrant) ----+
   |                                                   +--> Reciprocal Rank Fusion
   +--> BM25 over the whole corpus, with regulatory ---+           |
        synonym expansion (KYC -> customer due diligence)          v
                                              cross-encoder rerank (ms-marco-MiniLM-L-6-v2)
                                                                   |
                                         best passage below threshold? --> decline, no LLM call
                                                                   |
                                         Gemini answers from numbered passages, citing [n]
                                         (LLM unavailable --> quote the passages instead)
                                                                   |
                                         claim check: semantic support + figure check
                                         --> groundedness, citation precision, confidence
```

One implementation of this pipeline (`backend/pipeline.py`) serves the REST endpoint, the streaming
endpoint, jurisdiction comparison, the MCP server and the evaluation harness, so the scorecard
describes the code a user actually hits.

## Measured results

From `eval/SCORECARD.md`, produced by `python scripts/evaluate.py`. Corpus: 36 documents (23 official
instruments, 13 synthetic summaries), 5,946 passages.

### Retrieval ablation

30 in-scope questions, top 5 passages, no LLM involved.

| Configuration | Doc hit@1 | Doc hit@5 | Passage hit@5 | MRR | Latency |
|---|---|---|---|---|---|
| Dense only | 90.0% | 100.0% | 96.7% | 0.862 | 137 ms |
| BM25 only | 96.7% | 100.0% | 93.3% | 0.840 | 5 ms |
| Hybrid (RRF) | 93.3% | 100.0% | 100.0% | 0.933 | 142 ms |
| Dense + rerank | 93.3% | 100.0% | 100.0% | 0.950 | 1058 ms |
| **Hybrid + rerank** (production) | 93.3% | 100.0% | 100.0% | 0.923 | 1238 ms |

*Doc hit*: an expected instrument is in the top 5. *Passage hit*: a returned passage is from an
expected instrument and contains an expected fact. *MRR* is over the first passage hit. Latency is
on a laptop CPU.

What these numbers do and do not show:

- Fusing dense and BM25 lifts passage hit@5 from 96.7% (dense) and 93.3% (BM25) to 100%, and MRR
  from 0.86 to 0.93. Each retriever finds passages the other misses.
- The cross-encoder does not clearly improve ranking over fusion on this set, and it costs about one
  second on CPU. It stays in the pipeline for a different reason: its score is a calibrated
  relevance signal, which is what the abstention gate needs.
- With 30 questions, one question is 3.3 points. The gaps between the last three rows are within
  noise. The question set is too easy to separate them, and a harder set is the next step.

### Abstention

| Question type | Questions | Correct behaviour | Rate |
|---|---|---|---|
| In scope, should answer | 30 | 30 answered | 100% |
| Out of scope, should decline | 8 | 7 declined | 87.5% |

In-scope questions score 0.90 or more on the best reranked passage; out-of-scope questions score 0.06
or less, with one exception. "What documents do I need for a South African tourist visa?" scores
0.92, because the cross-encoder matches it to customer identification documents in the FIC Act. That
question passes the gate, and the grounded prompt is then the second line of defence. The threshold
(0.3) was chosen on this same set, so these rates are an upper bound.

### Generation

Groundedness, citation coverage and precision, fact accuracy and an LLM-judge rating need LLM quota,
and the scored run over the golden set has not been done yet (`eval/SCORECARD.md` will say how many
questions it covered). The six answers recorded for the demo give a first indication: groundedness
between 0.90 and 1.00, every claim cited, and no citation of a passage that was not supplied.

## The claim check

After an answer is generated it is split into claims. Section headings, the bibliography and
sentences that state a gap ("the passages do not give the penalty") are excluded. Each remaining
claim gets one of three statuses:

- **Supported**: a sentence in the retrieved passages matches it in meaning, and every figure in the
  claim appears in the retrieved text.
- **Partial**: the wording is supported, but an amount, time limit or section number in the claim is
  not found in any passage.
- **Unsupported**: no passage supports it.

The figure check exists because embeddings cannot do this job: "the threshold is NGN 5,000,000" and
"the threshold is NGN 10,000,000" are near-identical vectors. The check is deterministic, and it
normalises "5 million", "5,000,000" and "twenty-four hours".

When a claim carries a citation, LEXAURA also records whether the cited passage is one that supports
it. That gives citation precision.

Known limit: semantic support is similarity, not entailment. A claim that reverses the meaning of a
source sentence can still score as similar. A natural-language-inference model would narrow that gap
at the cost of a third model in memory.

## Run it locally

No Docker needed. Qdrant runs embedded.

```bash
git clone https://github.com/PatrickAttankurugu/lexaura.git
cd lexaura
python -m venv .venv
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-dev.txt

cp .env.example .env                      # set GOOGLE_API_KEY (optional, see below)
python scripts/ingest.py                  # about ten minutes on a laptop CPU, once
uvicorn backend.main:app --port 8000      # open http://localhost:8000
```

Without a `GOOGLE_API_KEY` the app still runs: answers are extractive (the best passages, quoted).

With Docker:

```bash
cp .env.example .env                      # set GOOGLE_API_KEY and ADMIN_API_KEY
docker compose up -d --build              # http://localhost:8080, ingests on first start
```

## Tests and evaluation

```bash
pytest                                        # 166 tests, a few seconds, no models or network
ruff check backend scripts tests

python scripts/evaluate.py --retrieval-only   # ablation + abstention, no LLM calls
python scripts/evaluate.py --limit 15 --no-judge   # adds generation metrics for 15 questions
python scripts/record_demo.py                 # refresh the recorded demo (7 LLM calls)
```

The tests replace the embedding model and the cross-encoder with deterministic fakes, and all
scoring logic is in pure functions, so CI runs without torch.

The free tier of `gemini-2.5-flash` allows about 20 requests a day. Retrieval and abstention
evaluation use no LLM calls and always cover the full question set. Generation metrics are limited
by quota, and the scorecard states how many questions the last run covered.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/query` | Answer with citations, claim check, timings and token usage |
| `POST` | `/api/query/stream` | The same over server-sent events |
| `POST` | `/api/compare` | Compare one topic across two to five jurisdictions |
| `GET` | `/api/documents` | The indexed corpus, with provenance and passage counts |
| `GET` | `/api/eval/scorecard` | The latest evaluation scorecard |
| `POST` | `/api/ingest` | Re-run ingestion (needs `X-API-Key`; disabled when no admin key is set) |
| `GET` | `/health` | `ok`, `initializing` or `degraded`, corpus size and pipeline settings |

```bash
curl -X POST http://localhost:8000/api/query \
  -H "Content-Type: application/json" \
  -d '{"question": "What enhanced due diligence applies to PEPs in Nigeria?", "jurisdiction": "nigeria", "include_trace": true}'
```

The response carries `answer_mode` (`generated`, `extractive` or `abstained`), `sources` (their
order is the citation numbering), `grounding` (per-claim status, supporting text, missing figures),
`citations`, `timings_ms`, `usage` and, with `include_trace`, the retrieval trace: both rank lists,
fusion scores and rerank scores for every candidate.

Stream events arrive in this order: `sources`, `token` (repeated), optionally `notice`, then `done`.
An `error` event replaces `done` if generation fails after text has been sent.

## MCP server

The same pipeline as MCP tools, for Claude Desktop, Cursor and other MCP clients.

| Tool | Purpose |
|---|---|
| `query_regulations` | A cited, verified answer with a grounding summary |
| `search_passages` | The reranked source passages, without generation |
| `list_documents` | The corpus |
| `health_check` | Corpus size and model configuration |

```json
{
  "mcpServers": {
    "lexaura": { "command": "fastmcp", "args": ["run", "backend/mcp_server.py"], "cwd": "/path/to/lexaura" }
  }
}
```

## Corpus

Official instruments include the FATF Recommendations and four FATF guidance papers, Nigeria's Money
Laundering (Prevention and Prohibition) Act 2022, BOFIA 2020 and three CBN instruments, Ghana's
Anti-Money Laundering Act 2020 (Act 1044) and Bank of Ghana and SEC guidelines, Kenya's POCAMLA and
the ESAAMLG mutual evaluation, and South Africa's FIC Act with FIC and SARB guidance. The full list
is in `backend/data/regulatory_sources.py` and in the app under **Corpus**.

Some regulators block automated downloads, and several documents are scanned images. Those are
stored in `backend/data/pdfs/`, with OCR text alongside the scans.

Thirteen **synthetic summaries** (`backend/data/fallback_content.py`) cover topics where no official
text was obtained. They are tagged `synthetic_fallback` at ingestion, labelled in the prompt, and
badged in the UI. They are not official text and should not be relied on.

## Design decisions

- **Reciprocal Rank Fusion over weighted score blending.** 2.0 added a keyword score to a cosine
  similarity. The two are on different scales, and the keyword score was computed only over the
  dense results, so it could not recall anything the embedding model had missed. RRF combines ranks
  and needs no tuning between scales.
- **BM25 in process.** The corpus is about six thousand passages. An inverted index in plain Python
  answers in five milliseconds and adds no service to run.
- **Structure-aware chunking.** Chunks follow paragraph and sentence boundaries, and record the page
  they start on and the nearest heading above them, so a citation can be checked in the PDF.
- **Deterministic chunk IDs.** Re-running ingestion upserts the same points instead of duplicating
  them.
- **A prompt with no example figures.** The 2.0 prompt included a worked example with an invented
  section number and threshold. Models copy the shape of an example, and sometimes its content.
- **Thinking disabled for Gemini 2.5 Flash.** Thinking tokens count against the output limit and can
  truncate the visible answer. This task is extraction from supplied text.
- **Single-file frontend.** No framework and no build step. The file is the whole UI.

## Limits

- The corpus is a snapshot. Regulations change, and this is a research aid, not legal advice.
- OCR text of scanned gazettes contains recognition errors, which show up in quoted passages.
- The golden set is small (30 in-scope, 8 out-of-scope questions) and its retrieval targets are
  matched by document title and expected facts, not by hand-labelled passages.
- The LLM judge is the same model family as the generator, so it is a soft signal.

## Repository

```
backend/     API, pipeline, ingestion, retrieval, generation, MCP server
frontend/    index.html (the UI) and demo-data.json (recorded answers)
eval/        golden_set.json, scorecard.json, SCORECARD.md
scripts/     ingest.py, evaluate.py, record_demo.py, deploy.sh
tests/       unit and API tests
docs/        design spec (2.0) and audit and plan (3.0)
```

Built by Patrick Attankurugu.
