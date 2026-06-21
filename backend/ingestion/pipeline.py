"""Orchestrates the full document ingestion pipeline."""

import uuid

from qdrant_client.models import PointStruct

from backend.data.fallback_content import FALLBACK_DOCUMENTS
from backend.data.regulatory_sources import REGULATORY_DOCS
from backend.ingestion.chunker import chunk_document
from backend.ingestion.embedder import embed_texts
from backend.ingestion.loader import load_document
from backend.retrieval.vector_store import get_qdrant_client, ensure_collection
from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("pipeline")


async def run_ingestion(force: bool = False) -> dict:
    """Run the full ingestion pipeline.

    Args:
        force: If True, re-ingest even if collection already has data.

    Returns:
        Stats dict with documents_processed, chunks_indexed, etc.
    """
    client = get_qdrant_client()
    ensure_collection(client)

    if not force:
        collection_info = client.get_collection(settings.collection_name)
        if collection_info.points_count and collection_info.points_count > 100:
            logger.info(
                "skipping_ingestion",
                points=collection_info.points_count,
                reason="collection already populated",
            )
            return {
                "status": "skipped",
                "documents_processed": 0,
                "chunks_indexed": 0,
                "existing_points": collection_info.points_count,
            }
    else:
        # Clear existing data to avoid duplicates on force re-ingestion
        logger.info("clearing_collection_for_reingestion")
        client.delete_collection(settings.collection_name)
        ensure_collection(client)

    all_chunks: list[dict] = []
    docs_processed = 0
    docs_failed = 0

    # Try loading live regulatory documents. These are verbatim official sources
    # (Acts, regulations, FATF standards) — tagged provenance "official_document".
    for doc in REGULATORY_DOCS:
        text = await load_document(doc["url"], doc["title"], doc.get("doc_type", "pdf"))
        if text:
            metadata = {
                "source_title": doc["title"],
                "regulatory_body": doc["body"],
                "country": doc["country"],
                "year": doc["year"],
                "category": doc["category"],
                "url": doc["url"],
                "provenance": "official_document",
            }
            chunks = chunk_document(text, metadata)
            all_chunks.extend(chunks)
            docs_processed += 1
        else:
            docs_failed += 1

    # Load fallback content (always, to ensure comprehensive coverage). This is
    # hand-authored synthetic regulatory text — tagged provenance "synthetic_fallback"
    # so the UI can flag it honestly and never pass it off as a verbatim gazette.
    for doc in FALLBACK_DOCUMENTS:
        metadata = {
            "source_title": doc["title"],
            "regulatory_body": doc["body"],
            "country": doc["country"],
            "year": doc["year"],
            "category": doc["category"],
            "url": doc.get("url", ""),
            "provenance": "synthetic_fallback",
        }
        chunks = chunk_document(doc["content"], metadata)
        all_chunks.extend(chunks)
        docs_processed += 1

    if not all_chunks:
        logger.error("no_chunks_generated")
        return {"status": "error", "documents_processed": 0, "chunks_indexed": 0}

    # Generate embeddings
    logger.info("generating_embeddings", total_chunks=len(all_chunks))
    texts = [c["text"] for c in all_chunks]
    embeddings = embed_texts(texts)

    # Upsert to Qdrant
    points = []
    for i, (chunk, embedding) in enumerate(zip(all_chunks, embeddings)):
        points.append(
            PointStruct(
                id=str(uuid.uuid4()),
                vector=embedding,
                payload={
                    "text": chunk["text"],
                    **chunk["metadata"],
                },
            )
        )

    # Upsert in batches of 100
    batch_size = 100
    for i in range(0, len(points), batch_size):
        batch = points[i : i + batch_size]
        client.upsert(collection_name=settings.collection_name, points=batch)
        logger.info("batch_upserted", batch_start=i, batch_size=len(batch))

    stats = {
        "status": "completed",
        "documents_processed": docs_processed,
        "documents_failed": docs_failed,
        "chunks_indexed": len(points),
    }
    logger.info("ingestion_complete", **stats)
    return stats
