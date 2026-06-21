# LEXAURA - African Regulatory Intelligence Platform
## Claude Code Build Instructions

> **2.0 UPDATE (2026-06-21):** This file is the original v1 build brief and is kept for history.
> The project has since shipped 2.0. Two things in here are now superseded:
> 1. **LLM:** LEXAURA commits to **Google Gemini 2.5 Flash** (`gemini-2.5-flash`), accessed through
>    `backend/generation/llm_provider.py`. Ignore all `Anthropic`/`ANTHROPIC_API_KEY`/`claude-3-5-haiku`
>    references below — the only secret needed is `GOOGLE_API_KEY`.
> 2. **Audience:** No longer Pastel-specific. LEXAURA is a general portfolio piece meant to impress
>    any recruiter, with AI/ML engineering depth (grounded citations, eval scorecard, RAG transparency)
>    as the headline. See `docs/superpowers/specs/2026-06-21-lexaura-2.0-design.md`.

---

## PROJECT OVERVIEW

You are building **LEXAURA** — an AI-powered regulatory intelligence platform for African financial institutions. It allows compliance officers to ask questions in natural language and receive instant, cited answers about African financial regulations (CBN, Bank of Ghana, FATF, FATF greylist countries, etc.).

This is a **portfolio/demo project** that must be:
- Visually stunning and professional (not a side project, looks like a funded startup)
- Fully functional end-to-end (RAG pipeline + real regulatory data + clean UI)
- Deployed and publicly accessible via a link
- Impressive enough to show to a fintech startup's founding team in an interview

**Target audience for the demo:** Pastel (pastel.africa), an enterprise AI compliance startup founded at Stanford. The interviewer is Abuzar Royesh, founder and CEO. He will be evaluating this as a signal of the candidate's ability to build production-grade AI systems for African RegTech.

---

## TECH STACK

### Backend
- **Python 3.11+**
- **FastAPI** — REST API server
- **LangChain** — RAG orchestration
- **Qdrant** — vector database (run via Docker)
- **sentence-transformers** — embeddings (`all-MiniLM-L6-v2`, runs locally, no API key needed)
- **Google Gemini API** — LLM for answer generation (`gemini-2.5-flash` for speed/cost; behind `llm_provider.py`)
- **PyMuPDF (fitz)** — PDF parsing
- **httpx** — async HTTP for regulatory document fetching
- **uvicorn** — ASGI server
- **python-dotenv** — env management

### Frontend
- **Single HTML file** — no build step, no npm, no React
- **Vanilla JS + CSS** — fast, no dependencies
- **Mobile-first, professional design**
- Dark/light professional color scheme (deep navy + gold/amber accents — conveys enterprise compliance)

### Infrastructure
- **Docker Compose** — orchestrates FastAPI + Qdrant
- **DigitalOcean Droplet** — deployment target (Ubuntu 22.04)
- **Nginx** — reverse proxy
- **Let's Encrypt / Certbot** (optional, if domain available)

---

## PROJECT STRUCTURE

Build exactly this structure:

```
lexaura/
├── CLAUDE.md                    # This file
├── docker-compose.yml           # Orchestrates app + qdrant
├── Dockerfile                   # FastAPI app container
├── .env.example                 # Template for env vars
├── .env                         # Actual env vars (gitignored)
├── .gitignore
├── requirements.txt
├── README.md
│
├── backend/
│   ├── main.py                  # FastAPI app, routes
│   ├── config.py                # Settings, env vars
│   ├── models.py                # Pydantic request/response models
│   │
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── loader.py            # Document loading (PDF + web)
│   │   ├── chunker.py           # Text splitting strategies
│   │   ├── embedder.py          # Sentence transformer embeddings
│   │   └── pipeline.py          # Orchestrates full ingestion
│   │
│   ├── retrieval/
│   │   ├── __init__.py
│   │   ├── vector_store.py      # Qdrant client wrapper
│   │   └── retriever.py         # Hybrid search (dense + keyword)
│   │
│   ├── generation/
│   │   ├── __init__.py
│   │   ├── prompts.py           # System + user prompt templates
│   │   └── generator.py         # Claude API call, streaming
│   │
│   ├── data/
│   │   └── regulatory_sources.py # URLs + metadata for all regulatory docs
│   │
│   └── utils/
│       ├── __init__.py
│       └── logger.py            # Structured logging
│
├── frontend/
│   └── index.html               # Single-file frontend (all CSS + JS inline)
│
├── scripts/
│   ├── ingest.py                # Run ingestion pipeline
│   └── deploy.sh                # DigitalOcean deployment script
│
└── nginx/
    └── lexaura.conf             # Nginx config
```

---

## REGULATORY DATA SOURCES

These are the documents to ingest. Build the ingestion pipeline to handle all of them.

### Source 1: Laws.Africa API (Primary)
Use the Laws.Africa API to fetch African financial legislation:
- Base URL: `https://api.laws.africa/v3/`
- Endpoint for legislation: `/akn/{country_code}/act/{year}/{number}/`
- Countries to cover: `ng` (Nigeria), `gh` (Ghana), `ke` (Kenya), `za` (South Africa), `tz` (Tanzania)
- No API key required for most endpoints (public domain legislation)

Key documents to fetch:
- Nigeria: Money Laundering (Prevention and Prohibition) Act 2022
- Nigeria: Banks and Other Financial Institutions Act 2020
- Ghana: Anti-Money Laundering Act 2008 (Act 749) + amendments
- Ghana: Banks and Specialised Deposit-Taking Institutions Act 2016 (Act 930)
- Kenya: Proceeds of Crime and Anti-Money Laundering Act
- South Africa: Financial Intelligence Centre Act

### Source 2: Direct PDF Downloads (Hardcoded URLs)
```python
REGULATORY_DOCS = [
    {
        "title": "FATF Recommendations 2023",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/recommendations/FATF%20Recommendations%202012.pdf.coredownload.inline.pdf",
        "category": "AML/CFT Standards",
        "year": 2023
    },
    {
        "title": "CBN AML/CFT/CPF Risk-Based Supervision Framework",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "url": "https://www.cbn.gov.ng/Out/2023/BSD/CBN%20AML%20CFT%20CPF%20Risk-Based%20Supervision%20Framework%202022.pdf",
        "category": "AML/CFT",
        "year": 2022
    },
    {
        "title": "CBN Revised AML/CFT Regulations 2022",
        "country": "Nigeria",
        "body": "Central Bank of Nigeria",
        "url": "https://www.cbn.gov.ng/Out/2022/CCD/CBN%20AML%20CFT%20Regulations%202022.pdf",
        "category": "AML/CFT Regulations",
        "year": 2022
    },
    {
        "title": "Bank of Ghana Anti-Money Laundering Directive 2018",
        "country": "Ghana",
        "body": "Bank of Ghana",
        "url": "https://www.bog.gov.gh/wp-content/uploads/2019/09/Anti-Money-Laundering-Directive-2018.pdf",
        "category": "AML Directive",
        "year": 2018
    },
    {
        "title": "FATF Guidance on Digital Identity",
        "country": "International",
        "body": "FATF",
        "url": "https://www.fatf-gafi.org/content/dam/fatf-gafi/guidance/Digital-Identity-Guidance.pdf.coredownload.inline.pdf",
        "category": "Digital Identity / KYC",
        "year": 2023
    },
]
```

### Fallback Strategy
If any URL fails (PDFs change), the ingestion pipeline must:
1. Log the failure clearly
2. Skip that document and continue
3. Use synthetic/sample regulatory text as placeholder if fewer than 5 documents load successfully
4. Never crash — partial ingestion is fine for demo purposes

### Synthetic Data Fallback
If live document fetching fails, embed this hardcoded knowledge as chunks so the demo always works:

Create a file `backend/data/fallback_content.py` with comprehensive text covering:
- CBN KYC requirements (Customer Due Diligence, Enhanced Due Diligence thresholds)
- CBN Suspicious Transaction Reporting requirements (24-hour rule, SAR format)
- FATF 40 Recommendations summary (especially R.10 Customer Due Diligence, R.20 Reporting of Suspicious Transactions)
- Bank of Ghana AML directives (transaction monitoring thresholds in GHS)
- FATF Greylisted African countries and implications
- Nigeria's NFIU reporting requirements
- Ghana Financial Intelligence Centre (FIC) requirements
- KYC tiers for African mobile money (MTN, Vodafone, Airtel)

Write this as detailed, realistic regulatory text — 2,000-3,000 words minimum. This ensures the demo works even if all external PDFs fail.

---

## CORE FEATURES TO BUILD

### Feature 1: Intelligent Q&A with Citations
- User types a question in the search bar
- System retrieves top 5 most relevant regulatory chunks
- Claude generates a structured answer with:
  - Direct answer in plain English
  - Specific regulatory references (Act name, section, year)
  - Practical compliance implications
  - Source citations with document titles

### Feature 2: Jurisdiction Filtering
- Dropdown to filter by country: All / Nigeria / Ghana / Kenya / South Africa / International (FATF)
- Filtering happens at retrieval level (metadata filter on Qdrant)

### Feature 3: Query Category Tags
- When displaying results, auto-tag the query type: KYC | AML | Reporting | Sanctions | Credit Risk | Digital Identity
- Simple keyword-based classification is fine

### Feature 4: Example Questions
- Pre-loaded example questions users can click to run:
  1. "What are CBN's KYC requirements for opening a corporate bank account in Nigeria?"
  2. "What is the threshold for filing a suspicious transaction report in Ghana?"
  3. "Which African countries are currently on the FATF greylist and what are the compliance implications?"
  4. "What enhanced due diligence measures apply to Politically Exposed Persons in Nigeria?"
  5. "What are the penalties for AML compliance failures for Nigerian banks?"
  6. "How does the Bank of Ghana define beneficial ownership for KYC purposes?"
  7. "What are the transaction monitoring requirements for mobile money operators in Africa?"

### Feature 5: Source Panel
- After each answer, show a collapsible "Sources" panel listing:
  - Document title
  - Regulatory body
  - Country
  - Year
  - Relevance snippet (first 150 chars of the retrieved chunk)

### Feature 6: Search History (Session)
- Keep last 5 queries in the session (localStorage)
- One-click to re-run

### Feature 7: Status Page / Health Check
- `/health` endpoint returns: `{"status": "ok", "documents_indexed": N, "model": "claude-3-5-haiku", "vector_db": "qdrant"}`

---

## API DESIGN

### POST /api/query
Request:
```json
{
  "question": "What are CBN KYC requirements?",
  "jurisdiction": "nigeria",   // optional: "all", "nigeria", "ghana", "kenya", "south_africa", "international"
  "top_k": 5                   // optional, default 5
}
```

Response:
```json
{
  "answer": "Under the CBN AML/CFT Regulations 2022...",
  "sources": [
    {
      "title": "CBN AML/CFT Regulations 2022",
      "body": "Central Bank of Nigeria",
      "country": "Nigeria",
      "year": 2022,
      "snippet": "Every financial institution shall verify the identity of...",
      "relevance_score": 0.89
    }
  ],
  "category": "KYC",
  "processing_time_ms": 1240,
  "jurisdiction_filter": "nigeria"
}
```

### POST /api/query/stream
Same request, but streams the answer token by token using Server-Sent Events.
This is the primary endpoint the frontend uses (streaming feels faster and more impressive).

### GET /api/documents
Returns list of all indexed documents with metadata.

### POST /api/ingest
Triggers re-ingestion (admin use). Returns job ID.

### GET /health
Health check.

---

## RAG PIPELINE IMPLEMENTATION

### Chunking Strategy
```python
# Use semantic chunking, not naive fixed-size
# Regulatory documents have natural section boundaries

CHUNK_CONFIG = {
    "chunk_size": 800,          # tokens
    "chunk_overlap": 150,       # tokens
    "separators": [
        "\n\n\n",               # Section breaks
        "\n\n",                 # Paragraph breaks
        ".\n",                  # Sentence + newline
        ". ",                   # Sentence boundary
        "\n",                   # Line break
    ]
}

# Each chunk must store metadata:
CHUNK_METADATA = {
    "source_title": str,
    "regulatory_body": str,
    "country": str,
    "year": int,
    "category": str,
    "chunk_index": int,
    "total_chunks": int,
    "url": str,
}
```

### Embedding Model
Use `sentence-transformers/all-MiniLM-L6-v2` — runs locally, fast, good quality.
Do NOT use OpenAI embeddings (adds cost/dependency).

```python
from sentence_transformers import SentenceTransformer
model = SentenceTransformer('all-MiniLM-L6-v2')
# Produces 384-dimensional vectors
```

### Qdrant Collection Setup
```python
COLLECTION_NAME = "lexaura_regulations"
VECTOR_SIZE = 384  # all-MiniLM-L6-v2 output dimension

# Create collection with cosine similarity
client.create_collection(
    collection_name=COLLECTION_NAME,
    vectors_config=VectorParams(
        size=VECTOR_SIZE,
        distance=Distance.COSINE
    )
)
```

### Retrieval
Use hybrid retrieval: dense vector search + keyword boost:
1. Dense search: top 10 by cosine similarity
2. Apply jurisdiction filter if specified
3. Re-rank by relevance score
4. Return top 5

### Generation Prompt
```python
SYSTEM_PROMPT = """You are LEXAURA, an expert AI regulatory intelligence assistant specializing in African financial compliance regulations. You help compliance officers, legal teams, and financial institutions understand and apply African regulatory requirements.

Your knowledge covers:
- Central Bank of Nigeria (CBN) regulations and directives
- Bank of Ghana (BoG) regulations  
- Central Bank of Kenya (CBK) requirements
- South African Reserve Bank (SARB) and FICA requirements
- FATF Recommendations and their African implementation
- Nigeria Financial Intelligence Unit (NFIU) requirements
- Ghana Financial Intelligence Centre (FIC) requirements
- Anti-Money Laundering and Countering the Financing of Terrorism (AML/CFT) frameworks across Africa

RESPONSE FORMAT:
Always structure your responses as follows:

**Direct Answer**
[Clear, concise answer to the specific question — 2-4 sentences]

**Regulatory Requirements**
[Specific requirements with regulation names, sections, and exact thresholds where applicable]

**Compliance Implications**
[What this means practically for a financial institution's compliance program]

**Key References**
[List the specific regulatory documents you are drawing from]

IMPORTANT RULES:
- Always cite specific regulations, sections, and years
- When citing thresholds (amounts, timeframes), be precise and state the currency
- If information is not in the provided context, say so clearly rather than hallucinating
- Flag when regulations may have been updated recently and recommend verification
- Use professional compliance terminology appropriate for senior banking compliance officers
- Keep answers factual, practical, and actionable"""

USER_PROMPT_TEMPLATE = """Based on the following regulatory context, answer this compliance question:

QUESTION: {question}

JURISDICTION FILTER: {jurisdiction}

REGULATORY CONTEXT:
{context}

Provide a comprehensive, cited answer following the format in your instructions. If the context doesn't fully answer the question, clearly indicate what information is missing and from which regulatory bodies the answer would typically come."""
```

---

## FRONTEND DESIGN

### Visual Identity
- **Name:** LEXAURA
- **Tagline:** "African Regulatory Intelligence, Powered by AI"
- **Color palette:**
  - Primary background: `#0a0e1a` (deep navy)
  - Secondary background: `#111827`
  - Card background: `#1a2035`
  - Accent/primary: `#d4a017` (gold/amber)
  - Accent secondary: `#2563eb` (blue)
  - Text primary: `#f9fafb`
  - Text secondary: `#9ca3af`
  - Border: `#1f2937`
  - Success: `#10b981`
  - Error: `#ef4444`

- **Typography:**
  - Headings: `'Inter', sans-serif` (700 weight)
  - Body: `'Inter', sans-serif` (400, 500 weight)
  - Monospace/code: `'JetBrains Mono', monospace` (for citations)
  - Load from Google Fonts

- **Logo:** Text-based — "LEXAURA" in gold with a small scales-of-justice or regulatory icon (use an SVG inline, do not use emoji)

### Layout
```
┌─────────────────────────────────────────────────┐
│  LEXAURA logo        [NG] [GH] [KE] [ZA] [All]  │  ← Header with jurisdiction pills
├─────────────────────────────────────────────────┤
│                                                   │
│  "African Regulatory Intelligence, Powered by AI" │  ← Hero tagline
│                                                   │
│  ┌─────────────────────────────────────────────┐ │
│  │  Ask a compliance question...          [→]  │ │  ← Search bar (prominent)
│  └─────────────────────────────────────────────┘ │
│                                                   │
│  Example questions: [CBN KYC] [FATF Greylist] [STR Ghana] ...  │
│                                                   │
├─────────────────────────────────────────────────┤
│  [Category badge]  [Processing time]             │
│                                                   │
│  Answer text with markdown rendering...           │  ← Answer panel
│                                                   │
│  ▼ Sources (3)                                   │  ← Collapsible sources
│    ├ CBN AML Regulations 2022 · Nigeria · 0.89   │
│    ├ FATF Recommendations · International · 0.82 │
│    └ ...                                          │
├─────────────────────────────────────────────────┤
│  Covered Jurisdictions: 🇳🇬 🇬🇭 🇰🇪 🇿🇦 + FATF    │  ← Footer
│  Documents indexed: N  |  Model: Claude 3.5 Haiku│
└─────────────────────────────────────────────────┘
```

### Key UX Details
- Search bar is the hero element — large, centered, prominent
- Streaming response — text appears token by token (typewriter effect)
- Loading state: animated gradient shimmer while waiting
- Sources panel is collapsed by default, expands on click with smooth animation
- Jurisdiction filter pills at the top — clicking them pre-filters all queries
- Mobile-first: on mobile, jurisdiction pills become a horizontal scroll
- Smooth scroll to answer section when response starts streaming
- Error states are friendly: "We couldn't find specific regulations for this query. Try rephrasing or check our covered jurisdictions."
- Footer shows live stats pulled from `/health` endpoint

### Markdown Rendering
The answer comes back as markdown. Render it properly:
- **Bold** text for regulation names
- Bullet lists for requirements
- Use a simple inline markdown parser (write it yourself in ~50 lines of JS — do not import a library)

---

## DOCKER COMPOSE

```yaml
version: '3.8'

services:
  qdrant:
    image: qdrant/qdrant:latest
    container_name: lexaura_qdrant
    ports:
      - "6333:6333"
      - "6334:6334"
    volumes:
      - qdrant_storage:/qdrant/storage
    restart: unless-stopped

  app:
    build: .
    container_name: lexaura_app
    ports:
      - "8000:8000"
    environment:
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - QDRANT_HOST=qdrant
      - QDRANT_PORT=6333
      - ENVIRONMENT=production
    depends_on:
      - qdrant
    volumes:
      - ./backend:/app/backend
      - model_cache:/app/.cache
    restart: unless-stopped

volumes:
  qdrant_storage:
  model_cache:
```

---

## DOCKERFILE

```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download the embedding model so container startup is fast
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

COPY backend/ ./backend/
COPY frontend/ ./frontend/

# Expose FastAPI
EXPOSE 8000

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

---

## REQUIREMENTS.TXT

```
fastapi==0.115.0
uvicorn[standard]==0.30.0
pydantic==2.9.0
pydantic-settings==2.5.0
langchain==0.3.0
langchain-community==0.3.0
qdrant-client==1.11.0
sentence-transformers==3.1.0
anthropic==0.34.0
PyMuPDF==1.24.0
httpx==0.27.0
python-dotenv==1.0.1
python-multipart==0.0.9
aiofiles==24.1.0
tenacity==9.0.0
structlog==24.4.0
torch==2.4.0
torchvision==0.19.0
transformers==4.44.0
```

---

## ENVIRONMENT VARIABLES

### .env.example
```
# Anthropic API Key (required)
ANTHROPIC_API_KEY=your_anthropic_api_key_here

# Qdrant Configuration
QDRANT_HOST=localhost
QDRANT_PORT=6333

# App Settings
ENVIRONMENT=development
LOG_LEVEL=INFO
MAX_TOKENS=2000
TEMPERATURE=0.1

# Frontend served from
STATIC_DIR=./frontend
```

---

## NGINX CONFIGURATION

```nginx
server {
    listen 80;
    server_name _;

    # Serve frontend
    location / {
        root /var/www/lexaura;
        try_files $uri $uri/ /index.html;
    }

    # Proxy API to FastAPI
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_cache_bypass $http_upgrade;
        
        # Important for SSE streaming
        proxy_buffering off;
        proxy_read_timeout 300s;
        proxy_connect_timeout 75s;
    }

    location /health {
        proxy_pass http://127.0.0.1:8000;
    }
}
```

---

## DEPLOYMENT SCRIPT

Create `scripts/deploy.sh`:

```bash
#!/bin/bash
set -e

echo "=== LEXAURA Deployment Script ==="
echo "Target: DigitalOcean Droplet (Ubuntu 22.04)"

# Step 1: System setup
echo "[1/6] Installing system dependencies..."
apt-get update -qq
apt-get install -y docker.io docker-compose nginx certbot python3-certbot-nginx curl

# Step 2: Start Docker
systemctl start docker
systemctl enable docker

# Step 3: Clone/update code
echo "[2/6] Setting up application..."
mkdir -p /opt/lexaura
cd /opt/lexaura

# Step 4: Set up env
echo "[3/6] Configuring environment..."
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Edit /opt/lexaura/.env with your ANTHROPIC_API_KEY before continuing"
    echo "Run: nano /opt/lexaura/.env"
    exit 1
fi

# Step 5: Build and start
echo "[4/6] Building Docker containers..."
docker-compose build
docker-compose up -d

# Step 6: Wait for containers, then run ingestion
echo "[5/6] Waiting for services to start..."
sleep 15

echo "[6/6] Running document ingestion pipeline..."
docker-compose exec app python scripts/ingest.py

# Step 7: Setup Nginx
echo "[7/7] Configuring Nginx..."
cp nginx/lexaura.conf /etc/nginx/sites-available/lexaura
ln -sf /etc/nginx/sites-available/lexaura /etc/nginx/sites-enabled/
nginx -t
systemctl reload nginx

echo ""
echo "=== DEPLOYMENT COMPLETE ==="
echo "LEXAURA is running at http://$(curl -s ifconfig.me)"
echo "API docs: http://$(curl -s ifconfig.me)/api/docs"
echo ""
echo "Next steps:"
echo "1. Point your domain to $(curl -s ifconfig.me)"
echo "2. Run: certbot --nginx -d yourdomain.com"
```

---

## INGESTION SCRIPT

Create `scripts/ingest.py` that:
1. Connects to Qdrant and creates collection if not exists
2. Checks if already indexed (skip if collection has >100 points)
3. Downloads each regulatory document with retry logic (3 attempts)
4. Falls back to synthetic data if download fails
5. Chunks documents using the config above
6. Generates embeddings in batches of 32
7. Upserts to Qdrant with full metadata
8. Prints final stats: `"Indexed N chunks from M documents"`

Add a `--force` flag to re-ingest everything.

---

## STARTUP BEHAVIOR

In `backend/main.py`:
1. On startup, check if Qdrant collection exists and has documents
2. If empty, automatically run ingestion in background
3. Serve a "Initializing..." response to the frontend while ingestion runs
4. Frontend polls `/health` every 3 seconds and shows a loading bar
5. Once ingestion completes, frontend becomes fully interactive

This means: **deploy once, it configures itself**.

---

## ERROR HANDLING PHILOSOPHY

- Never show raw error messages to users
- All errors return friendly, useful messages
- Log everything with structlog (structured JSON logs)
- The app must not crash on:
  - PDF download failure (skip + continue)
  - Qdrant connection failure on startup (retry 5x with backoff)
  - Claude API timeout (return partial response with note)
  - Empty query (friendly validation message)
  - Query returns no results (helpful empty state)

---

## DEMO SCENARIOS TO ENSURE WORK PERFECTLY

Test these exact queries during development — they must all return excellent answers:

1. **"What are CBN's KYC requirements for opening a corporate bank account?"**
   - Should cite: CBN AML/CFT Regulations 2022, specific sections on CDD
   - Should mention: BVN, CAC registration, beneficial ownership

2. **"Which African countries are currently on the FATF greylist?"**
   - Should cite: FATF, list current greylist countries
   - Should mention compliance implications for correspondent banking

3. **"What is the threshold for filing a suspicious transaction report in Ghana?"**
   - Should cite: Bank of Ghana AML Directive, AMLА 2008
   - Should mention: FIC reporting, timeframes

4. **"What enhanced due diligence applies to PEPs in Nigeria?"**
   - Should cite: CBN Regulations, FATF R.12
   - Should mention: senior management approval, source of wealth

5. **"What are the penalties for AML non-compliance for Nigerian banks?"**
   - Should cite: BOFIA 2020, CBN Regulations
   - Should mention: ₦10.7 billion in fines in 2024

---

## QUALITY STANDARDS

### Code Quality
- No print statements — use structlog
- No hardcoded secrets anywhere
- Type hints on all functions
- Docstrings on all classes and public methods
- Keep functions under 50 lines
- Follow PEP 8

### Performance
- Embedding generation: batch, not one-by-one
- API responses: stream by default
- Frontend: no blocking JS, everything async
- Target: <2s from question to first token streamed

### Security
- ANTHROPIC_API_KEY only in env vars, never in code
- Qdrant not exposed publicly (internal Docker network only)
- Input validation on all API endpoints (max question length: 500 chars)
- CORS configured for production domain

---

## README.md CONTENT

Write a professional README that:
- Opens with LEXAURA logo/name and one-line description
- Lists covered jurisdictions as flag emojis + country names
- Shows a "How it works" section (3 steps: Query → Retrieve → Generate)
- Architecture diagram (ASCII)
- Quick start (docker-compose up)
- API documentation
- Deployment instructions
- A note: "Built as part of a portfolio demonstrating production-grade AI systems for African RegTech"

---

## EXECUTION ORDER

Build in this exact order:

1. **Project structure** — create all directories and empty files
2. **`backend/data/regulatory_sources.py`** — document metadata
3. **`backend/data/fallback_content.py`** — synthetic regulatory content (write this comprehensively)
4. **`backend/config.py`** — settings with pydantic-settings
5. **`backend/ingestion/loader.py`** — PDF and web document loader
6. **`backend/ingestion/chunker.py`** — text splitting
7. **`backend/ingestion/embedder.py`** — sentence transformer wrapper
8. **`backend/retrieval/vector_store.py`** — Qdrant client
9. **`backend/retrieval/retriever.py`** — hybrid search
10. **`backend/generation/prompts.py`** — prompt templates
11. **`backend/generation/generator.py`** — Claude API streaming
12. **`backend/models.py`** — Pydantic models
13. **`backend/main.py`** — FastAPI app with all routes
14. **`scripts/ingest.py`** — ingestion runner
15. **`frontend/index.html`** — complete frontend
16. **`Dockerfile`** + **`docker-compose.yml`**
17. **`nginx/lexaura.conf`**
18. **`scripts/deploy.sh`**
19. **`README.md`**
20. **Test everything locally** — run ingestion, run the app, test all 5 demo queries

---

## FINAL CHECKS BEFORE DECLARING DONE

Run through this checklist:

- [ ] `docker-compose up` starts without errors
- [ ] Ingestion pipeline runs and indexes at least 50 chunks (from fallback if not from live PDFs)
- [ ] `/health` returns correct document count
- [ ] All 5 demo queries return cited answers
- [ ] Streaming works (text appears incrementally)
- [ ] Jurisdiction filter changes results
- [ ] Example question buttons work
- [ ] Sources panel expands/collapses
- [ ] Mobile layout looks good (test at 375px width)
- [ ] No API keys in any committed file
- [ ] `deploy.sh` is executable (`chmod +x`)

---

## NOTES FOR CLAUDE CODE

- **Be autonomous.** Do not stop to ask questions. Make reasonable decisions and move forward.
- **Prefer working code over perfect code.** Ship the demo, then improve.
- **The fallback content is as important as live data.** Write it well — it's what the interviewer will see.
- **The frontend must look like a funded startup, not a side project.** Spend real effort on the UI.
- **Test as you go.** After building the backend, test it before building the frontend.
- **If a dependency doesn't work, swap it for an equivalent.** The goal is a working demo.
- **The ingestion must be idempotent.** Running it twice should not duplicate data.
- **Use streaming for the main query endpoint.** It makes the demo feel alive and fast.
