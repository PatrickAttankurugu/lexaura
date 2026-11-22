"""Qdrant vector database client wrapper.

Two modes, one API:

* **Server** (default): connects to ``QDRANT_HOST:QDRANT_PORT``. Used in Docker.
* **Embedded**: set ``QDRANT_PATH`` to a directory and Qdrant runs in-process with
  on-disk storage. No server and no Docker, which is what the tests, the
  evaluation harness and local development use.
"""

from __future__ import annotations

import threading
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("vector_store")

_client: QdrantClient | None = None
_client_lock = threading.Lock()

# Cached corpus statistics, invalidated after every ingestion.
_stats_cache: dict[str, Any] | None = None
_stats_lock = threading.Lock()


def get_qdrant_client() -> QdrantClient:
    """Get or create the Qdrant client (singleton)."""
    global _client
    with _client_lock:
        if _client is None:
            if settings.qdrant_path:
                logger.info("opening_embedded_qdrant", path=settings.qdrant_path)
                _client = QdrantClient(path=settings.qdrant_path)
            else:
                logger.info(
                    "connecting_to_qdrant",
                    host=settings.qdrant_host,
                    port=settings.qdrant_port,
                )
                _client = QdrantClient(
                    host=settings.qdrant_host, port=settings.qdrant_port, timeout=30
                )
        return _client


def close_qdrant_client() -> None:
    """Close the client. Scripts call this before exit so embedded storage is released cleanly."""
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None


def vector_store_mode() -> str:
    """Return "embedded" or "server" for health reporting."""
    return "embedded" if settings.qdrant_path else "server"


def ensure_collection(client: QdrantClient) -> None:
    """Create the collection if it does not exist."""
    if client.collection_exists(settings.collection_name):
        return
    logger.info("creating_collection", name=settings.collection_name)
    client.create_collection(
        collection_name=settings.collection_name,
        vectors_config=VectorParams(size=settings.vector_size, distance=Distance.COSINE),
    )


def get_collection_count(client: QdrantClient) -> int:
    """Number of points (chunks) in the collection. 0 when it does not exist."""
    try:
        if not client.collection_exists(settings.collection_name):
            return 0
        return client.count(settings.collection_name, exact=True).count
    except Exception as e:
        logger.warning("collection_count_failed", error=str(e))
        raise


def scroll_all(client: QdrantClient, with_text: bool = True) -> list[dict]:
    """Return the payload of every point, paging until the collection is exhausted.

    Each item is the payload dict plus an ``id`` key. A single ``scroll`` call
    returns one page only, so anything that needs the whole corpus (document
    listing, the BM25 index) must page.
    """
    payload_selector: Any = True
    if not with_text:
        payload_selector = [
            "source_title", "regulatory_body", "country", "year",
            "category", "url", "provenance",
        ]
    items: list[dict] = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=settings.collection_name,
            limit=512,
            offset=offset,
            with_payload=payload_selector,
            with_vectors=False,
        )
        for p in points:
            item = dict(p.payload or {})
            item["id"] = str(p.id)
            items.append(item)
        if offset is None:
            break
    return items


def get_corpus_stats(client: QdrantClient | None = None) -> dict[str, Any]:
    """Per-document statistics for the whole corpus (cached until invalidated)."""
    global _stats_cache
    with _stats_lock:
        if _stats_cache is not None:
            return _stats_cache
        client = client or get_qdrant_client()
        docs: dict[str, dict[str, Any]] = {}
        total = 0
        if client.collection_exists(settings.collection_name):
            for payload in scroll_all(client, with_text=False):
                total += 1
                title = payload.get("source_title", "Unknown")
                doc = docs.get(title)
                if doc is None:
                    docs[title] = {
                        "title": title,
                        "body": payload.get("regulatory_body", "Unknown"),
                        "country": payload.get("country", "Unknown"),
                        "category": payload.get("category", ""),
                        "year": payload.get("year", 0),
                        "url": payload.get("url", ""),
                        "provenance": payload.get("provenance", "official_document"),
                        "chunk_count": 1,
                    }
                else:
                    doc["chunk_count"] += 1
        documents = sorted(docs.values(), key=lambda d: (d["country"], d["title"]))
        stats = {
            "chunks": total,
            "documents": len(documents),
            "official_documents": sum(1 for d in documents if d["provenance"] == "official_document"),
            "synthetic_documents": sum(1 for d in documents if d["provenance"] != "official_document"),
            "items": documents,
        }
        # Do not cache an empty corpus: ingestion may be about to fill it.
        if total:
            _stats_cache = stats
        return stats


def invalidate_corpus_stats() -> None:
    """Drop cached corpus statistics (call after ingestion)."""
    global _stats_cache
    with _stats_lock:
        _stats_cache = None
