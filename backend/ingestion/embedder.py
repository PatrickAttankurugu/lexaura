"""Sentence transformer embedding wrapper."""

from sentence_transformers import SentenceTransformer

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("embedder")

_model: SentenceTransformer | None = None


def get_model() -> SentenceTransformer:
    """Get or initialize the embedding model (singleton)."""
    global _model
    if _model is None:
        logger.info("loading_embedding_model", model=settings.embedding_model)
        _model = SentenceTransformer(settings.embedding_model)
        logger.info("embedding_model_loaded", model=settings.embedding_model)
    return _model


def embed_texts(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    """Generate embeddings for a list of texts in batches."""
    model = get_model()
    all_embeddings: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        embeddings = model.encode(batch, show_progress_bar=False)
        all_embeddings.extend(embeddings.tolist())
        logger.info("batch_embedded", batch_start=i, batch_size=len(batch))
    return all_embeddings


def embed_query(text: str) -> list[float]:
    """Generate embedding for a single query text."""
    model = get_model()
    return model.encode(text, show_progress_bar=False).tolist()
