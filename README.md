# LEXAURA

**African Regulatory Intelligence, Powered by AI**

LEXAURA is an AI-powered regulatory intelligence platform for African financial institutions. Compliance officers can ask questions in natural language and receive instant, cited answers about African financial regulations.

Available as both a **REST API** (FastAPI) and an **MCP server** (FastMCP) — any MCP-compatible client (Claude Desktop, Cursor, etc.) can query African regulations as a tool.

---

## What's new in 2.0

2.0 makes the AI engineering the headline, with a focus on **trust** — the hardest problem in regulatory RAG.

- **🛡 Faithfulness / citation grounding** — after each answer is generated, every claim is verified against the *retrieved source text*. Each claim is marked **Verified ✓** or **Unverified ⚠** and tied to the exact supporting passage, and the answer gets a real **groundedness score** (not a heuristic that just counts citation-shaped text). Confident hallucination is the core RegTech risk; this is engineered directly against it.
- **🎯 Two-stage retrieval with cross-encoder reranking** — the bi-encoder retrieves a candidate pool, then a cross-encoder (`ms-marco-MiniLM-L-6-v2`) re-scores it for a measurable relevance boost.
- **📊 Evaluation harness + published scorecard** — a golden set of African compliance Q&A scored on retrieval recall@k / MRR, groundedness, fact accuracy, and LLM-as-judge quality. See `scripts/evaluate.py` and the in-app **Quality** view (`GET /api/eval/scorecard`).
- **🔬 RAG transparency ("Behind the scenes")** — a toggle that exposes the live pipeline: query expansion, every candidate with its dense/keyword/rerank scores, and what was selected.
- **🏷 Honest provenance** — each source is labeled **Official** (verbatim regulation) or **Synthetic** (fallback summary text) so nothing is passed off as a gazette.
- **🔌 Single LLM commitment** — Google Gemini 2.5 Flash, behind a one-file `LLMProvider` abstraction so the model is swappable without touching the pipeline.

---

## Covered Jurisdictions

| Flag | Country | Regulatory Bodies |
|------|---------|-------------------|
| &#x1F1F3;&#x1F1EC; | Nigeria | CBN, NFIU, BOFIA |
| &#x1F1EC;&#x1F1ED; | Ghana | Bank of Ghana, FIC |
| &#x1F1F0;&#x1F1EA; | Kenya | Central Bank of Kenya |
| &#x1F1FF;&#x1F1E6; | South Africa | SARB, FIC (FICA) |
| &#x1F310; | International | FATF Recommendations |

---

## How It Works

```
1. QUERY        2. RETRIEVE         3. RERANK          4. GENERATE        5. VERIFY
   User asks a     Hybrid search       Cross-encoder      Gemini 2.5 Flash    Each claim checked
   compliance  --> (dense + BM25,  --> re-scores the  --> writes a cited  --> against the sources;
   question        synonym expand)     candidates         structured answer    groundedness scored
```

---

## Architecture

```
                    ┌──────────────────┐
                    │  MCP Clients     │
                    │  (Claude Desktop,│
                    │   Cursor, etc.)  │
                    └────────┬─────────┘
                             │ MCP Protocol
┌─────────────┐     ┌───────┴────────┐     ┌─────────────┐
│  Frontend    │────>│  FastAPI +     │────>│  Qdrant     │
│  (HTML/JS)  │<────│  FastMCP       │<────│  Vector DB  │
└─────────────┘     └───────┬────────┘     └─────────────┘
                            │
                     ┌──────┴───────┐
                     │  Gemini 2.5  │
                     │  Flash       │
                     └──────────────┘
```

**Stack:** Python 3.11 / FastAPI / FastMCP / LangChain / Qdrant / Sentence Transformers (bi-encoder + cross-encoder reranker) / Google Gemini 2.5 Flash

---

## Quick Start

```bash
# 1. Clone the repo
git clone https://github.com/PatrickAttankurugu/lexaura.git
cd lexaura

# 2. Set up environment
cp .env.example .env
# Edit .env and add your GOOGLE_API_KEY

# 3. Start with Docker Compose
docker-compose up --build

# The app will auto-ingest regulatory documents on first startup.
# Visit http://localhost:8000
```

---

## MCP Server

LEXAURA exposes regulatory intelligence as MCP tools that any compatible client can use.

### Available Tools

| Tool | Description |
|------|-------------|
| `query_regulations` | Ask compliance questions with jurisdiction filtering and cited answers |
| `list_documents` | List all indexed regulatory documents |
| `health_check` | Check system status and document counts |

### Usage

```bash
# Run the MCP server (stdio transport for Claude Desktop / Cursor)
fastmcp run backend/mcp_server.py

# Dev mode with MCP Inspector
fastmcp dev backend/mcp_server.py
```

### Claude Desktop Configuration

Add to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "lexaura": {
      "command": "fastmcp",
      "args": ["run", "backend/mcp_server.py"],
      "cwd": "/path/to/lexaura"
    }
  }
}
```

---

## REST API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/query` | Q&A with citations (non-streaming) |
| `POST` | `/api/query/stream` | Q&A with SSE streaming |
| `POST` | `/api/compare` | Compare a topic across multiple jurisdictions |
| `GET` | `/api/documents` | List indexed documents |
| `GET` | `/api/eval/scorecard` | Latest evaluation scorecard (quality metrics) |
| `POST` | `/api/ingest` | Trigger document re-ingestion (admin) |
| `GET` | `/health` | Health check + stats |

Pass `"include_trace": true` on a query to receive the RAG pipeline trace in the response.

### Evaluation

```bash
# Requires a populated Qdrant + GOOGLE_API_KEY. Writes eval/scorecard.json + eval/SCORECARD.md
python scripts/evaluate.py            # full golden set, with LLM judge
python scripts/evaluate.py --limit 5  # quick smoke run
python scripts/evaluate.py --no-judge # skip the LLM-as-judge axis (fewer LLM calls)
```

> **Free-tier note.** Google's free Gemini tier caps generation at **20 requests per day per
> model**. Retrieval metrics (recall@k, MRR) need no LLM and cover the full golden set; the
> generation-dependent axes (groundedness, fact accuracy, LLM-judge) require one+ call per question,
> so a full 30-question judged run needs a **paid key** or must be split across days. To produce a
> real scorecard within the free budget, run `python scripts/evaluate.py --limit 15 --no-judge`.
> The same daily cap applies to the live demo — a paid `GOOGLE_API_KEY` (or routing the
> `LLMProvider` to another backend) removes it.

### Example Query

```bash
curl -X POST http://localhost:8000/api/query \
  -H "Content-Type: application/json" \
  -d '{"question": "What are CBN KYC requirements?", "jurisdiction": "nigeria"}'
```

---

## Deployment

### DigitalOcean / Ubuntu Server

```bash
# Copy project to server
scp -r lexaura/ user@server:/opt/lexaura/

# Run deployment script
ssh user@server "cd /opt/lexaura && chmod +x scripts/deploy.sh && sudo scripts/deploy.sh"
```

The deployment script installs Docker, Nginx, builds containers, runs ingestion, and configures the reverse proxy.

---

## Project Structure

```
lexaura/
├── backend/
│   ├── main.py              # FastAPI app + routes
│   ├── mcp_server.py        # FastMCP server with regulatory tools
│   ├── config.py            # Settings (pydantic-settings)
│   ├── models.py            # Request/response models
│   ├── ingestion/           # Document loading, chunking, embedding
│   ├── retrieval/           # Qdrant vector search
│   ├── generation/          # Gemini API + prompts
│   └── data/                # Regulatory sources + fallback content
├── frontend/
│   └── index.html           # Single-file frontend
├── scripts/
│   ├── ingest.py            # Standalone ingestion runner
│   └── deploy.sh            # Server deployment script
├── nginx/
│   └── lexaura.conf         # Nginx reverse proxy config
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

---

## Data Sources

- **Live PDFs:** FATF Recommendations, CBN AML/CFT Regulations, Bank of Ghana AML Directive, FATF Digital Identity Guidance
- **Fallback content:** Comprehensive synthetic regulatory text covering CBN KYC, STR requirements, FATF 40 Recommendations, mobile money KYC tiers, BOFIA penalties, and more — ensures the demo always works

---

Built as part of a portfolio demonstrating production-grade AI systems for African RegTech.
