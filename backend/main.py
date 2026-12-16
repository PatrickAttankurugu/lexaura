"""FastAPI application: routes, startup and middleware.

The routes are thin. Retrieval, generation and verification live in
:mod:`backend.pipeline`; this module handles HTTP concerns only (validation,
rate limiting, caching, SSE framing, admin auth, health).
"""

import asyncio
import hashlib
import hmac
import json
import re
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from backend import __version__
from backend.config import settings
from backend.generation.generator import classify_risk, generate_answer_stream, generate_comparison
from backend.generation.llm_provider import (
    LLMError,
    active_model_name,
    classify_llm_error,
    llm_configured,
    missing_key_message,
)
from backend.ingestion.pipeline import needs_ingestion, run_ingestion
from backend.models import (
    CompareRequest,
    CompareResponse,
    CorpusResponse,
    HealthResponse,
    QueryRequest,
    QueryResponse,
    SessionQueryRequest,
    SessionResponse,
)
from backend.pipeline import (
    UNVERIFIED,
    abstention_payload,
    answer_question,
    describe_question,
    fallback_payload,
    format_source,
    verify_answer,
)
from backend.retrieval.retriever import VALID_JURISDICTIONS, aretrieve_full
from backend.retrieval.vector_store import (
    get_collection_count,
    get_corpus_stats,
    get_qdrant_client,
    vector_store_mode,
)
from backend.uploads.parsing import UploadError
from backend.uploads.session import SessionIndex
from backend.uploads.session import store as upload_store
from backend.utils.logger import get_logger, setup_logging

logger = get_logger("main")


# --- Rate limiting -----------------------------------------------------------

def client_ip(request: Request) -> str:
    """The caller's IP. Behind a reverse proxy every request arrives from the
    proxy, so with TRUST_PROXY the first X-Forwarded-For hop is used instead."""
    if settings.trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=client_ip)


def llm_endpoint_limits() -> str:
    """Per-IP limits for endpoints that can call the LLM: ``RATE_LIMIT_QUERY`` plus ``RATE_LIMIT_LLM``.

    One limit string per route, because stacked slowapi decorators would count
    each request twice.
    """
    parts = [p.strip() for p in (settings.rate_limit_query, settings.rate_limit_llm) if p and p.strip()]
    return ";".join(parts)


# --- Response cache (LRU with TTL) --------------------------------------------

_cache: OrderedDict[str, tuple[float, dict]] = OrderedDict()
CACHE_TTL = 3600
CACHE_MAX = 200
_cache_lock = asyncio.Lock()


def _cache_key(question: str, jurisdiction: str, top_k: int) -> str:
    raw = f"{' '.join(question.lower().split())}|{jurisdiction}|{top_k}|{active_model_name()}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def _cache_get(key: str) -> dict | None:
    async with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        stored_at, data = entry
        if time.time() - stored_at >= CACHE_TTL:
            del _cache[key]
            return None
        _cache.move_to_end(key)
        return dict(data)


async def _cache_set(key: str, data: dict) -> None:
    # Only real generated answers are cached. A fallback or an abstention should
    # be retried next time, when the model or the corpus may have changed.
    if data.get("answer_mode") != "generated":
        return
    async with _cache_lock:
        _cache[key] = (time.time(), {**data, "trace": None})
        while len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)


# --- Startup ------------------------------------------------------------------

ingestion_status: dict = {"running": False, "completed": False, "error": None}
_background_tasks: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def _background_ingest(force: bool = False) -> None:
    ingestion_status.update(running=True, error=None)
    try:
        stats = await run_ingestion(force=force)
        ingestion_status["completed"] = stats.get("status") in ("completed", "skipped")
        if stats.get("status") == "error":
            ingestion_status["error"] = "Ingestion produced no chunks."
    except Exception as e:
        ingestion_status["error"] = str(e)
        logger.error("background_ingestion_failed", error=str(e))
    finally:
        ingestion_status["running"] = False


def _warm_models() -> None:
    """Load the embedding model, the reranker and the BM25 index before the first query."""
    try:
        from backend.ingestion.embedder import embed_query
        from backend.retrieval.bm25 import get_bm25_index
        from backend.retrieval.reranker import rerank

        embed_query("warm up")
        get_bm25_index()
        if settings.rerank_enabled:
            rerank("warm up", [{"text": "warm up"}], 1)
        logger.info("models_warmed")
    except Exception as e:
        logger.warning("model_warmup_failed", error=str(e))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: ingest on first start, then warm the models."""
    setup_logging()
    logger.info("starting_lexaura", environment=settings.environment, version=__version__)
    if settings.environment == "production" and not settings.admin_api_key:
        logger.warning("admin_api_key_not_set", effect="POST /api/ingest is disabled")

    async def _startup() -> None:
        try:
            count = await asyncio.to_thread(get_collection_count, get_qdrant_client())
        except Exception as e:
            logger.warning("qdrant_not_ready", error=str(e))
            count = 0
        if needs_ingestion(count):
            logger.info("triggering_background_ingestion", current_count=count)
            await _background_ingest()
        else:
            ingestion_status["completed"] = True
            logger.info("collection_ready", points=count)
        await asyncio.to_thread(_warm_models)

    _spawn(_startup())
    yield
    logger.info("shutting_down_lexaura")


app = FastAPI(
    title="LEXAURA",
    description="Grounded question answering over African financial regulation.",
    version=__version__,
    lifespan=lifespan,
)
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def _rate_limited(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests from this address. Please try again later."},
    )


# Credentials are never used, so a wildcard origin is safe and valid here.
origins = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
    expose_headers=["X-Request-ID"],
)

_HTML_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Attach a request ID to logs and responses, and set security headers."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Content-Security-Policy"] = _HTML_CSP
    return response


frontend_dir = Path(__file__).parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")


# --- Helpers ------------------------------------------------------------------

def _require_admin(api_key: str | None) -> None:
    """Admin endpoints fail closed: no configured key means no access at all."""
    if not settings.admin_api_key:
        raise HTTPException(status_code=403, detail="Admin endpoints are disabled on this server.")
    if not api_key or not hmac.compare_digest(api_key, settings.admin_api_key):
        raise HTTPException(status_code=403, detail="Invalid or missing admin API key.")


def _validate_jurisdiction(jurisdiction: str) -> str:
    """Return the normalised jurisdiction, or raise 422."""
    value = jurisdiction.lower()
    if value not in VALID_JURISDICTIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid jurisdiction '{jurisdiction}'. Must be one of: {', '.join(sorted(VALID_JURISDICTIONS))}",
        )
    return value


def _require_ready() -> None:
    if ingestion_status["running"]:
        raise HTTPException(
            status_code=503,
            detail="LEXAURA is indexing its documents. Please try again in a minute.",
        )


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _pipeline_info() -> dict:
    return {
        "retrieval_mode": settings.retrieval_mode,
        "embedding_model": settings.embedding_model,
        "reranker_model": settings.reranker_model if settings.rerank_enabled else None,
        "rrf_k": settings.rrf_k,
        "fetch_k": settings.fetch_k,
        "abstain_threshold": settings.abstain_threshold,
        "grounding_threshold": settings.grounding_threshold,
        "chunk_size": settings.chunk_size,
    }


# --- Routes -------------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def serve_frontend():
    index_path = frontend_dir / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"message": "LEXAURA API is running. Frontend not found."}


@app.get("/config.js", include_in_schema=False)
async def serve_frontend_config():
    """The frontend's optional API-base override. Served same-origin it is empty."""
    path = frontend_dir / "config.js"
    if not path.exists():
        raise HTTPException(status_code=404, detail="No frontend config.")
    return FileResponse(str(path), media_type="application/javascript")


@app.get("/demo-data.json", include_in_schema=False)
async def serve_demo_data():
    path = frontend_dir / "demo-data.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="No recorded demo data.")
    return FileResponse(str(path), media_type="application/json")


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Liveness and readiness. ``degraded`` means the API is up but cannot answer."""
    documents = chunks = 0
    store_ok = True
    try:
        stats = await asyncio.to_thread(get_corpus_stats)
        documents, chunks = stats["documents"], stats["chunks"]
    except Exception as e:
        store_ok = False
        logger.warning("health_vector_store_unreachable", error=str(e))

    if ingestion_status["running"]:
        status = "initializing"
    elif not store_ok or ingestion_status["error"] or needs_ingestion(chunks):
        status = "degraded"
    else:
        status = "ok"

    return HealthResponse(
        status=status,
        documents_indexed=documents,
        chunks_indexed=chunks,
        model=active_model_name(),
        llm_configured=llm_configured(),
        vector_db="qdrant",
        vector_db_mode=vector_store_mode(),
        environment=settings.environment,
        version=__version__,
        ingestion_error=ingestion_status["error"],
        pipeline=_pipeline_info(),
        uploads_enabled=settings.uploads_enabled,
    )


@app.post("/api/query", response_model=QueryResponse)
@limiter.limit(llm_endpoint_limits)
async def query(body: QueryRequest, request: Request):
    """Answer a compliance question with cited, verified passages."""
    jurisdiction = _validate_jurisdiction(body.jurisdiction)
    _require_ready()

    key = _cache_key(body.question, jurisdiction, body.top_k)
    bypass_cache = body.include_trace or body.include_full_context
    if not bypass_cache:
        cached = await _cache_get(key)
        if cached:
            cached.update(cached=True, processing_time_ms=0)
            return QueryResponse(**cached)

    result = await answer_question(
        body.question,
        jurisdiction,
        body.top_k,
        include_trace=body.include_trace,
        include_full_context=body.include_full_context,
    )
    if not result["sources"]:
        raise HTTPException(
            status_code=404,
            detail="No documents are indexed for this jurisdiction. Try the 'all' filter.",
        )
    if not bypass_cache:
        await _cache_set(key, result)
    return QueryResponse(**result)


@app.post("/api/query/stream")
@limiter.limit(llm_endpoint_limits)
async def query_stream(body: QueryRequest, request: Request):
    """Stream an answer as Server-Sent Events.

    Events, in order: ``sources`` (passages and labels), ``token`` (answer text,
    repeated), optionally ``notice`` (the answer is extractive or an abstention),
    then ``done`` (grounding, citations, confidence, timings, usage). An ``error``
    event replaces ``done`` if generation fails after text was already sent.
    """
    jurisdiction = _validate_jurisdiction(body.jurisdiction)
    _require_ready()
    start = time.perf_counter()
    key = _cache_key(body.question, jurisdiction, body.top_k)

    cached = None if body.include_trace else await _cache_get(key)
    if cached:
        async def replay():
            yield _sse({"type": "sources", **{k: cached[k] for k in ("sources", "category", "risk_level", "follow_up_questions")}, "trace": None})
            answer = cached["answer"]
            for i in range(0, len(answer), 48):
                yield _sse({"type": "token", "token": answer[i : i + 48]})
            yield _sse({
                "type": "done", "cached": True, "processing_time_ms": int((time.perf_counter() - start) * 1000),
                **{k: cached.get(k) for k in ("answer_mode", "notice", "confidence", "grounding", "citations", "timings_ms", "usage")},
            })

        return StreamingResponse(replay(), media_type="text/event-stream", headers=_SSE_HEADERS)

    retrieval = await aretrieve_full(body.question, jurisdiction, body.top_k, with_trace=body.include_trace)
    sources = retrieval.sources
    if not sources:
        raise HTTPException(
            status_code=404,
            detail="No documents are indexed for this jurisdiction. Try the 'all' filter.",
        )
    labels = describe_question(body.question)
    formatted = [format_source(s) for s in sources]

    async def event_generator():
        timings = dict(retrieval.timings_ms)
        yield _sse({"type": "sources", "sources": formatted, **labels, "trace": retrieval.trace})

        result: dict = {"answer_mode": "generated", "notice": None, "usage": None}
        answer = ""
        if retrieval.abstain:
            result.update(abstention_payload(retrieval))
            answer = result["answer"]
            yield _sse({"type": "notice", "answer_mode": "abstained", "message": result["notice"]})
            yield _sse({"type": "token", "token": answer})
            verification = dict(UNVERIFIED)
        else:
            usage: dict = {}
            t0 = time.perf_counter()
            first_token_ms = None
            try:
                if not llm_configured():
                    raise LLMError("auth", missing_key_message())
                async for token in generate_answer_stream(body.question, sources, jurisdiction, usage):
                    if first_token_ms is None:
                        first_token_ms = int((time.perf_counter() - t0) * 1000)
                    answer += token
                    yield _sse({"type": "token", "token": token})
                result["usage"] = {"model": active_model_name(), **usage}
            except Exception as e:  # noqa: BLE001 - reported to the client below
                error = classify_llm_error(e)
                logger.warning("stream_generation_failed", kind=error.kind, error=str(error)[:200])
                if answer:
                    # Text is already on screen: say it was cut short and stop.
                    yield _sse({"type": "error", "kind": error.kind, "message": "The answer was interrupted. Please try again."})
                    return
                result.update(fallback_payload(body.question, sources, error))
                answer = result["answer"]
                yield _sse({"type": "notice", "answer_mode": "extractive", "kind": error.kind, "message": result["notice"]})
                yield _sse({"type": "token", "token": answer})
            timings["generate_ms"] = int((time.perf_counter() - t0) * 1000)
            if first_token_ms is not None:
                timings["first_token_ms"] = first_token_ms

            if result["answer_mode"] == "generated":
                t0 = time.perf_counter()
                verification = await asyncio.to_thread(verify_answer, body.question, answer, sources, jurisdiction)
                timings["verify_ms"] = int((time.perf_counter() - t0) * 1000)
            else:
                verification = dict(UNVERIFIED)

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        yield _sse({
            "type": "done", "cached": False, "processing_time_ms": elapsed_ms,
            "answer_mode": result["answer_mode"], "notice": result["notice"],
            "timings_ms": timings, "usage": result["usage"], **verification,
        })
        await _cache_set(key, {
            "answer": answer, "sources": formatted, "jurisdiction_filter": jurisdiction,
            "processing_time_ms": elapsed_ms, "timings_ms": timings, **labels, **result, **verification,
        })
        logger.info(
            "stream_query_completed",
            question=body.question[:80],
            jurisdiction=jurisdiction,
            answer_mode=result["answer_mode"],
            groundedness=(verification.get("grounding") or {}).get("score"),
            processing_time_ms=elapsed_ms,
        )

    return StreamingResponse(event_generator(), media_type="text/event-stream", headers=_SSE_HEADERS)


_SSE_HEADERS = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}


@app.post("/api/compare", response_model=CompareResponse)
@limiter.limit(llm_endpoint_limits)
async def compare_jurisdictions(body: CompareRequest, request: Request):
    """Compare how several jurisdictions regulate one topic."""
    jurisdictions = list(dict.fromkeys(_validate_jurisdiction(j) for j in body.jurisdictions))
    if "all" in jurisdictions or len(jurisdictions) < 2:
        raise HTTPException(status_code=422, detail="Choose at least two specific jurisdictions to compare.")
    _require_ready()
    start = time.perf_counter()

    retrievals = await asyncio.gather(
        *(aretrieve_full(body.topic, j, body.top_k) for j in jurisdictions)
    )
    # Passages that failed the relevance gate are dropped per jurisdiction, so the
    # model is told a jurisdiction has nothing instead of being handed noise.
    by_jurisdiction = {
        j: ([] if r.abstain else r.sources) for j, r in zip(jurisdictions, retrievals)
    }
    flat = [s for sources in by_jurisdiction.values() for s in sources]
    if not flat:
        raise HTTPException(status_code=404, detail="No relevant passages were found for this comparison.")

    try:
        if not llm_configured():
            raise LLMError("auth", missing_key_message())
        generated = await generate_comparison(body.topic, by_jurisdiction)
    except Exception as e:  # noqa: BLE001
        error = classify_llm_error(e)
        logger.error("comparison_generation_failed", kind=error.kind, error=str(error)[:200])
        if error.kind == "rate_limit":
            raise HTTPException(status_code=429, detail="The language model's quota is used up for now. Comparison needs the model; please try again later.") from e
        raise HTTPException(status_code=503, detail="The language model is unavailable, and comparison needs it. Please try again shortly.") from e

    verification = await asyncio.to_thread(verify_answer, body.topic, generated.text, flat, "all")
    return CompareResponse(
        topic=body.topic,
        jurisdictions=jurisdictions,
        synthesis=generated.text,
        sources=[format_source(s) for s in flat],
        sources_by_jurisdiction={j: len(s) for j, s in by_jurisdiction.items()},
        grounding=verification["grounding"],
        citations=verification["citations"],
        processing_time_ms=int((time.perf_counter() - start) * 1000),
        risk_level=classify_risk(body.topic),
        usage={"model": active_model_name(), "input_tokens": generated.input_tokens, "output_tokens": generated.output_tokens},
    )


@app.get("/api/documents", response_model=CorpusResponse)
async def list_documents():
    """Every indexed document with its chunk count and provenance."""
    try:
        return await asyncio.to_thread(get_corpus_stats)
    except Exception as e:
        logger.error("list_documents_failed", error=str(e))
        raise HTTPException(status_code=503, detail="The document index is not reachable.") from e


@app.get("/api/eval/scorecard")
async def eval_scorecard():
    """The latest evaluation scorecard written by ``scripts/evaluate.py``."""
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
async def trigger_ingest(request: Request, force: bool = False, x_api_key: str | None = Header(default=None)):
    """Re-run ingestion (admin only). ``force=true`` rebuilds the collection."""
    _require_admin(x_api_key)
    if ingestion_status["running"]:
        return {"status": "already_running"}
    _spawn(_background_ingest(force=force))
    logger.info("ingestion_triggered", source="api", force=force)
    return {"status": "started", "force": force}



# --- Upload mode --------------------------------------------------------------

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _require_uploads() -> None:
    if not settings.uploads_enabled:
        raise HTTPException(status_code=403, detail="Upload mode is disabled on this server.")


def _get_session(session_id: str) -> SessionIndex:
    _require_uploads()
    session = upload_store.get(session_id) if _SESSION_ID_RE.match(session_id) else None
    if session is None:
        raise HTTPException(status_code=404, detail="This upload session does not exist or has expired.")
    return session


async def _read_capped(request: Request, limit: int) -> bytes:
    """Read the request body, stopping with 413 as soon as it passes ``limit``."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=413, detail=f"The file is larger than the {limit // (1024 * 1024)} MB limit.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(status_code=413, detail=f"The file is larger than the {limit // (1024 * 1024)} MB limit.")
    return bytes(body)


@app.post("/api/sessions", response_model=SessionResponse, status_code=201)
@limiter.limit(settings.rate_limit_upload)
async def create_session(request: Request):
    """Start a private upload session. The returned ``session_id`` is its only key."""
    _require_uploads()
    session = upload_store.create()
    logger.info("upload_session_created", active=len(upload_store))
    return session.describe()


@app.get("/api/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str):
    """The documents in a session and the time left before it expires."""
    return _get_session(session_id).describe()


@app.delete("/api/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str):
    """Drop a session and everything uploaded to it."""
    _require_uploads()
    if not (_SESSION_ID_RE.match(session_id) and upload_store.delete(session_id)):
        raise HTTPException(status_code=404, detail="This upload session does not exist or has expired.")


@app.post("/api/sessions/{session_id}/documents", response_model=SessionResponse, status_code=201)
@limiter.limit(settings.rate_limit_upload)
async def upload_document(session_id: str, request: Request, filename: str):
    """Upload one PDF, DOCX or text file as the raw request body.

    ``filename`` (query parameter) gives the extension, which the file's own
    bytes must confirm. The body is read into memory with a hard size cap and
    is never written to disk.
    """
    session = _get_session(session_id)
    data = await _read_capped(request, settings.upload_max_file_bytes)
    try:
        await asyncio.to_thread(session.add_document, filename, data)
    except UploadError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message) from e
    return session.describe()


@app.post("/api/sessions/{session_id}/query", response_model=QueryResponse)
@limiter.limit(llm_endpoint_limits)
async def query_session(session_id: str, body: SessionQueryRequest, request: Request):
    """Answer a question from the session's documents, with citations and a claim check.

    The same pipeline as ``/api/query``. Answers are never cached.
    """
    session = _get_session(session_id)
    if not session.chunk_count:
        raise HTTPException(status_code=409, detail="Upload a document to this session before asking.")
    result = await answer_question(
        body.question, "all", body.top_k, include_trace=body.include_trace, index=session
    )
    result["jurisdiction_filter"] = "uploaded"
    return QueryResponse(**result)
