"""Orchestrates the full document ingestion pipeline.

Ingestion is idempotent: every chunk gets a deterministic ID derived from its
document, position and content, so running the pipeline twice upserts the same
points instead of duplicating them. CPU-bound work (PDF parsing, embedding,
upserts) runs in worker threads so the API keeps answering ``/health`` while a
first-start ingestion is in progress.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid

from qdrant_client.models import PointStruct

from backend.config import settings
from backend.data.fallback_content import FALLBACK_DOCUMENTS
from backend.data.regulatory_sources import REGULATORY_DOCS
from backend.ingestion.chunker import Page, chunk_pages
from backend.ingestion.embedder import embed_texts
from backend.ingestion.loader import load_pages
from backend.retrieval.vector_store import (
    ensure_collection,
    get_collection_count,
    get_qdrant_client,
    invalidate_corpus_stats,
)
from backend.utils.logger import get_logger

logger = get_logger("pipeline")

_ID_NAMESPACE = uuid.UUID("6f1d3c52-8a44-4c0b-9e57-2b1f0a7d9c11")
_UPSERT_BATCH = 128


def chunk_id(source_title: str, provenance: str, chunk_index: int, text: str) -> str:
    """Deterministic point ID: same document, position and text give the same ID."""
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
    return str(uuid.uuid5(_ID_NAMESPACE, f"{provenance}|{source_title}|{chunk_index}|{digest}"))


def needs_ingestion(point_count: int) -> bool:
    """Single readiness rule shared by startup and the pipeline itself."""
    return point_count < settings.min_points_ready


def _metadata(doc: dict, provenance: str) -> dict:
    return {
        "source_title": doc["title"],
        "regulatory_body": doc["body"],
        "country": doc["country"],
        "year": doc["year"],
        "category": doc["category"],
        "url": doc.get("url", ""),
        "provenance": provenance,
    }


async def _collect_chunks() -> tuple[list[dict], list[dict]]:
    """Load and chunk every source. Returns (chunks, per-document report)."""
    all_chunks: list[dict] = []
    report: list[dict] = []

    # Official sources: verbatim Acts, regulations and FATF standards.
    for doc in REGULATORY_DOCS:
        pages = await load_pages(doc["url"], doc["title"], doc.get("doc_type", "pdf"))
        if not pages:
            report.append({"title": doc["title"], "status": "failed", "chunks": 0})
            continue
        # A PDF that came back as one unnumbered page was read from OCR text.
        is_ocr = doc.get("doc_type", "pdf") == "pdf" and all(p.number is None for p in pages)
        chunks = await asyncio.to_thread(
            chunk_pages, pages, _metadata(doc, "official_document"), short_headings=is_ocr
        )
        all_chunks.extend(chunks)
        report.append({"title": doc["title"], "status": "ok", "chunks": len(chunks)})

    # Synthetic fallback: hand-written summaries, always tagged as such so the
    # UI and the evaluation can tell them apart from official text.
    for doc in FALLBACK_DOCUMENTS:
        chunks = chunk_pages(
            [Page(number=None, text=doc["content"])], _metadata(doc, "synthetic_fallback")
        )
        all_chunks.extend(chunks)
        report.append({"title": doc["title"], "status": "ok", "chunks": len(chunks)})

    return all_chunks, report


def _embed_and_upsert(chunks: list[dict]) -> int:
    """Embed chunks and upsert them. Blocking: run in a worker thread."""
    client = get_qdrant_client()
    embeddings = embed_texts([c["text"] for c in chunks])
    points = [
        PointStruct(
            id=chunk_id(
                chunk["metadata"]["source_title"],
                chunk["metadata"]["provenance"],
                chunk["metadata"]["chunk_index"],
                chunk["text"],
            ),
            vector=embedding,
            payload={"text": chunk["text"], **chunk["metadata"]},
        )
        for chunk, embedding in zip(chunks, embeddings)
    ]
    for i in range(0, len(points), _UPSERT_BATCH):
        client.upsert(collection_name=settings.collection_name, points=points[i : i + _UPSERT_BATCH])
    return len(points)


async def run_ingestion(force: bool = False) -> dict:
    """Run the full ingestion pipeline.

    Args:
        force: Rebuild the collection from scratch even when it is populated.

    Returns:
        Stats: status, documents_processed, documents_failed, chunks_indexed.
    """
    client = get_qdrant_client()
    await asyncio.to_thread(ensure_collection, client)

    if force:
        logger.info("clearing_collection_for_reingestion")
        await asyncio.to_thread(client.delete_collection, settings.collection_name)
        await asyncio.to_thread(ensure_collection, client)
    else:
        existing = await asyncio.to_thread(get_collection_count, client)
        if not needs_ingestion(existing):
            logger.info("skipping_ingestion", points=existing, reason="collection already populated")
            return {
                "status": "skipped",
                "documents_processed": 0,
                "documents_failed": 0,
                "chunks_indexed": 0,
                "existing_points": existing,
            }

    chunks, report = await _collect_chunks()
    if not chunks:
        logger.error("no_chunks_generated")
        return {"status": "error", "documents_processed": 0, "documents_failed": len(report), "chunks_indexed": 0}

    logger.info("generating_embeddings", total_chunks=len(chunks))
    indexed = await asyncio.to_thread(_embed_and_upsert, chunks)

    invalidate_corpus_stats()
    # The BM25 index is built from the collection, so it must be rebuilt too.
    from backend.retrieval.bm25 import invalidate_bm25_index

    invalidate_bm25_index()

    stats = {
        "status": "completed",
        "documents_processed": sum(1 for r in report if r["status"] == "ok"),
        "documents_failed": sum(1 for r in report if r["status"] == "failed"),
        "chunks_indexed": indexed,
        "failed_titles": [r["title"] for r in report if r["status"] == "failed"],
    }
    logger.info("ingestion_complete", **{k: v for k, v in stats.items() if k != "failed_titles"})
    return stats
