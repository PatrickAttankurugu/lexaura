"""FastAPI application — routes, startup, and middleware."""

import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from backend.config import settings
from backend.generation.generator import (
    classify_query,
    classify_risk,
    compute_confidence,
    generate_answer,
    generate_answer_stream,
    generate_comparison,
    generate_follow_ups,
)
from backend.generation.grounding import verify_grounding
from backend.ingestion.pipeline import run_ingestion
from backend.models import (
    CompareRequest,
    CompareResponse,
    ConfidenceBreakdown,
    DocumentInfo,
    HealthResponse,
    JurisdictionComparison,
    QueryRequest,
    QueryResponse,
    SourceDocument,
)
from backend.retrieval.retriever import aretrieve, aretrieve_traced, VALID_JURISDICTIONS
from backend.retrieval.vector_store import get_qdrant_client, get_collection_count
from backend.utils.logger import get_logger, setup_logging

logger = get_logger("main")

# --- Rate limiter ---
limiter = Limiter(key_func=get_remote_address)

# --- Response cache (LRU with TTL) ---
_cache: OrderedDict[str, tuple[float, dict]] = OrderedDict()
CACHE_TTL = 3600  # 1 hour
CACHE_MAX = 100
_cache_lock = asyncio.Lock()


def _cache_key(question: str, jurisdiction: str) -> str:
    return hashlib.sha256(f"{question.lower().strip()}|{jurisdiction}".encode()).hexdigest()


async def _cache_get(key: str) -> dict | None:
    async with _cache_lock:
        if key in _cache:
            ts, data = _cache[key]
            if time.time() - ts < CACHE_TTL:
                _cache.move_to_end(key)
                return data
            del _cache[key]
    return None


async def _cache_set(key: str, data: dict) -> None:
    async with _cache_lock:
        _cache[key] = (time.time(), data)
        if len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)


# --- Ingestion state ---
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
    version="2.0.0",
    lifespan=lifespan,
)

# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# CORS — configurable per environment
origins = [o.strip() for o in settings.allowed_origins.split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend static files
frontend_dir = Path(__file__).parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")


def _format_sources(sources: list[dict], include_full_context: bool = False) -> list[SourceDocument]:
    """Format retrieved sources into response models.

    When ``include_full_context`` is set, each source also carries the complete
    untruncated chunk text in ``full_text`` (opt-in, for external eval harnesses).
    """
    return [
        SourceDocument(
            title=s["source_title"],
            body=s["regulatory_body"],
            country=s["country"],
            year=s["year"],
            snippet=s["text"][:150],
            relevance_score=s["relevance_score"],
            provenance=s.get("provenance", "official_document"),
            full_text=s["text"] if include_full_context else None,
        )
        for s in sources
    ]


def _require_admin(api_key: str | None) -> None:
    """Verify admin API key if one is configured."""
    if settings.admin_api_key and api_key != settings.admin_api_key:
        raise HTTPException(status_code=403, detail="Invalid or missing admin API key.")


def _validate_jurisdiction(jurisdiction: str) -> None:
    """Raise 422 if jurisdiction is not recognized."""
    if jurisdiction.lower() not in VALID_JURISDICTIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid jurisdiction '{jurisdiction}'. Must be one of: {', '.join(sorted(VALID_JURISDICTIONS))}",
        )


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
        model=settings.llm_model,
        vector_db="qdrant",
        environment=settings.environment,
    )


@app.post("/api/query", response_model=QueryResponse)
@limiter.limit(settings.rate_limit_query)
async def query(body: QueryRequest, request: Request):
    """Answer a regulatory compliance question with citations."""
    _validate_jurisdiction(body.jurisdiction)

    if ingestion_status["running"]:
        raise HTTPException(
            status_code=503,
            detail="System is initializing. Please wait a moment and try again.",
        )

    start = time.time()

    # Check cache (bypassed for trace and full-context requests, which must run
    # the live pipeline rather than serve a cached response missing that data)
    ck = _cache_key(body.question, body.jurisdiction)
    bypass_cache = body.include_trace or body.include_full_context
    if not bypass_cache:
        cached = await _cache_get(ck)
        if cached:
            logger.info("cache_hit", question=body.question[:80])
            cached["processing_time_ms"] = 0
            return QueryResponse(**cached)

    trace = None
    if body.include_trace:
        sources, trace = await aretrieve_traced(
            question=body.question, jurisdiction=body.jurisdiction, top_k=body.top_k
        )
    else:
        sources = await aretrieve(
            question=body.question, jurisdiction=body.jurisdiction, top_k=body.top_k
        )

    if not sources:
        raise HTTPException(
            status_code=404,
            detail="No relevant regulatory documents found. Try rephrasing your question or broadening the jurisdiction filter.",
        )

    try:
        answer = await generate_answer(
            question=body.question,
            sources=sources,
            jurisdiction=body.jurisdiction,
        )
    except Exception as e:
        error_msg = str(e)
        logger.error("generation_error", error=error_msg, error_type=type(e).__name__)
        if "429" in error_msg or "RESOURCE_EXHAUSTED" in error_msg or "quota" in error_msg.lower():
            raise HTTPException(
                status_code=429,
                detail="The AI service is temporarily rate-limited. Please wait a moment and try again.",
            )
        raise HTTPException(
            status_code=502,
            detail="Failed to generate an answer. Please try again shortly.",
        )

    category = classify_query(body.question)
    risk_level = classify_risk(body.question)
    grounding = verify_grounding(answer, sources)
    confidence = compute_confidence(
        body.question, sources, answer, body.jurisdiction, groundedness=grounding["score"]
    )
    follow_ups = generate_follow_ups(body.question, category)
    elapsed_ms = int((time.time() - start) * 1000)

    result = {
        "answer": answer,
        "sources": [s.model_dump() for s in _format_sources(sources, body.include_full_context)],
        "category": category,
        "processing_time_ms": elapsed_ms,
        "jurisdiction_filter": body.jurisdiction,
        "confidence": confidence,
        "grounding": grounding,
        "follow_up_questions": follow_ups,
        "risk_level": risk_level,
        "trace": trace,
    }
    if not bypass_cache:
        await _cache_set(ck, result)

    logger.info(
        "query_completed",
        question=body.question[:80],
        jurisdiction=body.jurisdiction,
        category=category,
        risk_level=risk_level,
        confidence=confidence["overall"],
        sources_count=len(sources),
        processing_time_ms=elapsed_ms,
    )

    return QueryResponse(**result)


@app.post("/api/query/stream")
@limiter.limit(settings.rate_limit_query)
async def query_stream(body: QueryRequest, request: Request):
    """Stream a regulatory compliance answer using Server-Sent Events."""
    _validate_jurisdiction(body.jurisdiction)

    if ingestion_status["running"]:
        raise HTTPException(
            status_code=503,
            detail="System is initializing. Please wait a moment and try again.",
        )

    trace = None
    if body.include_trace:
        sources, trace = await aretrieve_traced(
            question=body.question, jurisdiction=body.jurisdiction, top_k=body.top_k
        )
    else:
        sources = await aretrieve(
            question=body.question, jurisdiction=body.jurisdiction, top_k=body.top_k
        )

    if not sources:
        raise HTTPException(
            status_code=404,
            detail="No relevant regulatory documents found.",
        )

    category = classify_query(body.question)
    risk_level = classify_risk(body.question)
    follow_ups = generate_follow_ups(body.question, category)
    start = time.time()

    async def event_generator():
        sources_data = [s.model_dump() for s in _format_sources(sources)]
        yield f"data: {json.dumps({'type': 'sources', 'sources': sources_data, 'category': category, 'risk_level': risk_level, 'follow_up_questions': follow_ups, 'trace': trace})}\n\n"

        full_answer = ""
        try:
            async for token in generate_answer_stream(
                question=body.question,
                sources=sources,
                jurisdiction=body.jurisdiction,
            ):
                full_answer += token
                yield f"data: {json.dumps({'type': 'token', 'token': token})}\n\n"
        except Exception as e:
            logger.error("stream_generation_failed", error=str(e), question=body.question[:80])
            yield f"data: {json.dumps({'type': 'error', 'message': 'Generation failed. Please try again.'})}\n\n"
            return

        # Verify grounding, then compute confidence after the answer is complete.
        grounding = verify_grounding(full_answer, sources)
        confidence = compute_confidence(
            body.question, sources, full_answer, body.jurisdiction, groundedness=grounding["score"]
        )
        elapsed_ms = int((time.time() - start) * 1000)

        yield f"data: {json.dumps({'type': 'done', 'processing_time_ms': elapsed_ms, 'confidence': confidence, 'grounding': grounding})}\n\n"

        logger.info(
            "stream_query_completed",
            question=body.question[:80],
            jurisdiction=body.jurisdiction,
            category=category,
            risk_level=risk_level,
            confidence=confidence["overall"],
            sources_count=len(sources),
            processing_time_ms=elapsed_ms,
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/compare", response_model=CompareResponse)
@limiter.limit(settings.rate_limit_query)
async def compare_jurisdictions(body: CompareRequest, request: Request):
    """Compare regulatory requirements across multiple jurisdictions."""
    for j in body.jurisdictions:
        _validate_jurisdiction(j)

    if ingestion_status["running"]:
        raise HTTPException(
            status_code=503,
            detail="System is initializing. Please wait a moment and try again.",
        )

    start = time.time()

    # Retrieve sources for each jurisdiction in parallel
    retrieve_tasks = {
        j: aretrieve(question=body.topic, jurisdiction=j, top_k=body.top_k)
        for j in body.jurisdictions
    }
    results = {}
    for j, task in retrieve_tasks.items():
        results[j] = await task

    # Check we have at least some sources
    total_sources = sum(len(s) for s in results.values())
    if total_sources == 0:
        raise HTTPException(
            status_code=404,
            detail="No relevant regulatory documents found for comparison.",
        )

    # Generate comparison
    try:
        synthesis = await generate_comparison(body.topic, results)
    except Exception as e:
        error_msg = str(e)
        if "429" in error_msg or "RESOURCE_EXHAUSTED" in error_msg:
            raise HTTPException(status_code=429, detail="AI service rate-limited. Try again shortly.")
        logger.error("comparison_generation_failed", error=error_msg)
        raise HTTPException(status_code=502, detail="Failed to generate comparison.")

    # Build comparison response
    comparisons = []
    for j in body.jurisdictions:
        sources = results.get(j, [])
        formatted = _format_sources(sources)
        comparisons.append(
            JurisdictionComparison(
                jurisdiction=j,
                summary="",
                key_requirements=[],
                sources=formatted,
            )
        )

    risk_level = classify_risk(body.topic)
    elapsed_ms = int((time.time() - start) * 1000)

    logger.info(
        "comparison_completed",
        topic=body.topic[:80],
        jurisdictions=body.jurisdictions,
        processing_time_ms=elapsed_ms,
    )

    return CompareResponse(
        topic=body.topic,
        comparisons=comparisons,
        synthesis=synthesis,
        processing_time_ms=elapsed_ms,
        risk_level=risk_level,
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


@app.get("/api/eval/scorecard")
async def eval_scorecard():
    """Serve the latest evaluation scorecard produced by scripts/evaluate.py.

    Returns the published quality metrics (retrieval recall@k, MRR, groundedness,
    fact accuracy, LLM-judge quality). Returns a friendly status if no scorecard
    has been generated yet.
    """
    scorecard_path = Path(__file__).parent.parent / "eval" / "scorecard.json"
    if not scorecard_path.exists():
        return {"status": "unavailable", "message": "No evaluation scorecard has been generated yet."}
    try:
        return json.loads(scorecard_path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.error("scorecard_read_failed", error=str(e))
        return {"status": "error", "message": "Could not read the scorecard."}


@app.post("/api/ingest")
@limiter.limit(settings.rate_limit_admin)
async def trigger_ingest(request: Request, x_api_key: str | None = Header(default=None)):
    """Trigger re-ingestion of documents (admin only)."""
    _require_admin(x_api_key)

    if ingestion_status["running"]:
        return {"status": "already_running"}

    asyncio.create_task(_background_ingest())
    logger.info("ingestion_triggered", source="api")
    return {"status": "started"}
