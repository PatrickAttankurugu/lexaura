"""FastAPI application — routes, startup, and middleware."""

import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend.config import settings
from backend.generation.generator import (
    classify_query,
    generate_answer,
    generate_answer_stream,
)
from backend.ingestion.pipeline import run_ingestion
from backend.models import (
    DocumentInfo,
    HealthResponse,
    QueryRequest,
    QueryResponse,
    SourceDocument,
)
from backend.retrieval.retriever import retrieve
from backend.retrieval.vector_store import get_qdrant_client, get_collection_count
from backend.utils.logger import get_logger, setup_logging

logger = get_logger("main")

ingestion_status = {"running": False, "completed": False, "error": None}


async def _background_ingest() -> None:
    """Run ingestion in background on startup if needed."""
    ingestion_status["running"] = True
    try:
        stats = await run_ingestion(force=False)
        ingestion_status["completed"] = True
        logger.info("background_ingestion_done", **stats)
    except Exception as e:
        ingestion_status["error"] = str(e)
        logger.error("background_ingestion_failed", error=str(e))
    finally:
        ingestion_status["running"] = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup and shutdown."""
    setup_logging()
    logger.info("starting_lexaura", environment=settings.environment)

    # Check Qdrant and trigger ingestion if empty
    try:
        client = get_qdrant_client()
        count = get_collection_count(client)
        if count < 50:
            logger.info("triggering_background_ingestion", current_count=count)
            asyncio.create_task(_background_ingest())
        else:
            ingestion_status["completed"] = True
            logger.info("collection_ready", points=count)
    except Exception as e:
        logger.warning("qdrant_not_ready", error=str(e))
        asyncio.create_task(_background_ingest())

    yield
    logger.info("shutting_down_lexaura")


app = FastAPI(
    title="LEXAURA",
    description="African Regulatory Intelligence, Powered by AI",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend static files
frontend_dir = Path(__file__).parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")


@app.get("/")
async def serve_frontend():
    """Serve the frontend HTML."""
    index_path = frontend_dir / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"message": "LEXAURA API is running. Frontend not found."}


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint."""
    try:
        client = get_qdrant_client()
        count = get_collection_count(client)
    except Exception:
        count = 0

    return HealthResponse(
        status="initializing" if ingestion_status["running"] else "ok",
        documents_indexed=count,
        model="claude-3-5-haiku",
        vector_db="qdrant",
        environment=settings.environment,
    )


@app.post("/api/query", response_model=QueryResponse)
async def query(request: QueryRequest):
    """Answer a regulatory compliance question with citations."""
    if ingestion_status["running"]:
        raise HTTPException(
            status_code=503,
            detail="System is initializing. Please wait a moment and try again.",
        )

    start = time.time()

    sources = retrieve(
        question=request.question,
        jurisdiction=request.jurisdiction,
        top_k=request.top_k,
    )

    if not sources:
        raise HTTPException(
            status_code=404,
            detail="No relevant regulatory documents found. Try rephrasing your question or broadening the jurisdiction filter.",
        )

    answer = generate_answer(
        question=request.question,
        sources=sources,
        jurisdiction=request.jurisdiction,
    )

    category = classify_query(request.question)
    elapsed_ms = int((time.time() - start) * 1000)

    return QueryResponse(
        answer=answer,
        sources=[
            SourceDocument(
                title=s["source_title"],
                body=s["regulatory_body"],
                country=s["country"],
                year=s["year"],
                snippet=s["text"][:150],
                relevance_score=s["relevance_score"],
            )
            for s in sources
        ],
        category=category,
        processing_time_ms=elapsed_ms,
        jurisdiction_filter=request.jurisdiction,
    )


@app.post("/api/query/stream")
async def query_stream(request: QueryRequest):
    """Stream a regulatory compliance answer using Server-Sent Events."""
    if ingestion_status["running"]:
        raise HTTPException(
            status_code=503,
            detail="System is initializing. Please wait a moment and try again.",
        )

    sources = retrieve(
        question=request.question,
        jurisdiction=request.jurisdiction,
        top_k=request.top_k,
    )

    if not sources:
        raise HTTPException(
            status_code=404,
            detail="No relevant regulatory documents found.",
        )

    category = classify_query(request.question)
    start = time.time()

    async def event_generator():
        import json

        # Send sources first
        sources_data = [
            {
                "title": s["source_title"],
                "body": s["regulatory_body"],
                "country": s["country"],
                "year": s["year"],
                "snippet": s["text"][:150],
                "relevance_score": s["relevance_score"],
            }
            for s in sources
        ]
        yield f"data: {json.dumps({'type': 'sources', 'sources': sources_data, 'category': category})}\n\n"

        # Stream answer tokens
        async for token in generate_answer_stream(
            question=request.question,
            sources=sources,
            jurisdiction=request.jurisdiction,
        ):
            yield f"data: {json.dumps({'type': 'token', 'token': token})}\n\n"

        elapsed_ms = int((time.time() - start) * 1000)
        yield f"data: {json.dumps({'type': 'done', 'processing_time_ms': elapsed_ms})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/documents")
async def list_documents():
    """List all indexed documents with metadata."""
    try:
        client = get_qdrant_client()
        results = client.scroll(
            collection_name=settings.collection_name,
            limit=1000,
            with_payload=True,
            with_vectors=False,
        )

        docs: dict[str, DocumentInfo] = {}
        for point in results[0]:
            payload = point.payload or {}
            title = payload.get("source_title", "Unknown")
            if title not in docs:
                docs[title] = DocumentInfo(
                    title=title,
                    body=payload.get("regulatory_body", "Unknown"),
                    country=payload.get("country", "Unknown"),
                    category=payload.get("category", ""),
                    year=payload.get("year", 0),
                    chunk_count=1,
                )
            else:
                docs[title].chunk_count += 1

        return list(docs.values())
    except Exception as e:
        logger.error("list_documents_failed", error=str(e))
        return []


@app.post("/api/ingest")
async def trigger_ingest():
    """Trigger re-ingestion of documents."""
    if ingestion_status["running"]:
        return {"status": "already_running"}

    asyncio.create_task(_background_ingest())
    return {"status": "started"}
