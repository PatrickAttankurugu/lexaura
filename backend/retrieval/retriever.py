"""Hybrid search retriever combining dense vector search with metadata filtering."""

from qdrant_client.models import Filter, FieldCondition, MatchValue

from backend.config import settings
from backend.ingestion.embedder import embed_query
from backend.retrieval.vector_store import get_qdrant_client
from backend.utils.logger import get_logger

logger = get_logger("retriever")

JURISDICTION_MAP = {
    "nigeria": "Nigeria",
    "ghana": "Ghana",
    "kenya": "Kenya",
    "south_africa": "South Africa",
    "international": "International",
    "all": None,
}


def retrieve(question: str, jurisdiction: str = "all", top_k: int = 5) -> list[dict]:
    """Retrieve relevant regulatory chunks for a question.

    Args:
        question: The compliance question to search for.
        jurisdiction: Country filter (or 'all').
        top_k: Number of results to return.

    Returns:
        List of dicts with text, metadata, and relevance_score.
    """
    client = get_qdrant_client()
    query_vector = embed_query(question)

    search_filter = None
    country_value = JURISDICTION_MAP.get(jurisdiction.lower())
    if country_value:
        search_filter = Filter(
            must=[FieldCondition(key="country", match=MatchValue(value=country_value))]
        )

    results = client.search(
        collection_name=settings.collection_name,
        query_vector=query_vector,
        query_filter=search_filter,
        limit=top_k * 2,  # Fetch more for re-ranking
        with_payload=True,
    )

    retrieved = []
    for point in results[:top_k]:
        payload = point.payload or {}
        retrieved.append(
            {
                "text": payload.get("text", ""),
                "source_title": payload.get("source_title", "Unknown"),
                "regulatory_body": payload.get("regulatory_body", "Unknown"),
                "country": payload.get("country", "Unknown"),
                "year": payload.get("year", 0),
                "category": payload.get("category", ""),
                "url": payload.get("url", ""),
                "relevance_score": round(point.score, 4),
            }
        )

    logger.info(
        "retrieval_complete",
        question_length=len(question),
        jurisdiction=jurisdiction,
        results=len(retrieved),
    )
    return retrieved
