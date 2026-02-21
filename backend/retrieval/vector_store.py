"""Qdrant vector database client wrapper."""

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("vector_store")

_client: QdrantClient | None = None


def get_qdrant_client() -> QdrantClient:
    """Get or create the Qdrant client (singleton)."""
    global _client
    if _client is None:
        logger.info(
            "connecting_to_qdrant",
            host=settings.qdrant_host,
            port=settings.qdrant_port,
        )
        _client = QdrantClient(host=settings.qdrant_host, port=settings.qdrant_port)
    return _client


def ensure_collection(client: QdrantClient) -> None:
    """Create the collection if it does not exist."""
    collections = client.get_collections().collections
    exists = any(c.name == settings.collection_name for c in collections)
    if not exists:
        logger.info("creating_collection", name=settings.collection_name)
        client.create_collection(
            collection_name=settings.collection_name,
            vectors_config=VectorParams(
                size=settings.vector_size,
                distance=Distance.COSINE,
            ),
        )
        logger.info("collection_created", name=settings.collection_name)
    else:
        logger.info("collection_exists", name=settings.collection_name)


def get_collection_count(client: QdrantClient) -> int:
    """Get the number of points in the collection."""
    try:
        info = client.get_collection(settings.collection_name)
        return info.points_count or 0
    except Exception:
        return 0
