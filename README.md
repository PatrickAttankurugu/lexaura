# LEXAURA

**African Regulatory Intelligence, Powered by AI**

LEXAURA is an AI-powered regulatory intelligence platform for African financial institutions. Compliance officers can ask questions in natural language and receive instant, cited answers about African financial regulations.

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
1. QUERY          2. RETRIEVE              3. GENERATE
   User asks a       Semantic search          Claude generates a
   compliance  --->  across regulatory  --->  structured answer
   question          documents (Qdrant)       with citations
```

---

## Architecture

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│  Frontend    │────>│  FastAPI     │────>│  Qdrant     │
│  (HTML/JS)  │<────│  Backend     │<────│  Vector DB  │
└─────────────┘     └──────┬───────┘     └─────────────┘
                           │
                    ┌──────┴───────┐
                    │  Claude API  │
                    │  (Haiku)     │
                    └──────────────┘
```

**Stack:** Python 3.11 / FastAPI / LangChain / Qdrant / Sentence Transformers / Anthropic Claude / Single-file HTML frontend

---

## Quick Start

```bash
# 1. Clone the repo
git clone https://github.com/yourusername/lexaura.git
cd lexaura

# 2. Set up environment
cp .env.example .env
# Edit .env and add your ANTHROPIC_API_KEY

# 3. Start with Docker Compose
docker-compose up --build

# The app will auto-ingest regulatory documents on first startup.
# Visit http://localhost:8000
```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/query` | Q&A with citations (non-streaming) |
| `POST` | `/api/query/stream` | Q&A with SSE streaming |
| `GET` | `/api/documents` | List indexed documents |
| `POST` | `/api/ingest` | Trigger document re-ingestion |
| `GET` | `/health` | Health check + stats |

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
│   ├── config.py            # Settings (pydantic-settings)
│   ├── models.py            # Request/response models
│   ├── ingestion/           # Document loading, chunking, embedding
│   ├── retrieval/           # Qdrant vector search
│   ├── generation/          # Claude API + prompts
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
