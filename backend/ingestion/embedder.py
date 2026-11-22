"""Sentence-transformer embedding wrapper.

The model import is lazy so modules that only need the pure-Python parts of the
pipeline (and the unit tests) do not pay for loading torch.
"""

from __future__ import annotations

import threading
from typing import Any

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("embedder")

_model: Any = None
_model_lock = threading.Lock()


def get_model() -> Any:
    """Get or initialise the embedding model (thread-safe singleton)."""
    global _model
    with _model_lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer

            logger.info("loading_embedding_model", model=settings.embedding_model)
            _model = SentenceTransformer(settings.embedding_model)
        return _model


def embed_texts(texts: list[str], batch_size: int = 64) -> list[list[float]]:
    """Embed a list of texts in batches. Vectors are L2-normalised."""
    if not texts:
        return []
    vectors = get_model().encode(
        texts, batch_size=batch_size, show_progress_bar=False, normalize_embeddings=True
    )
    return vectors.tolist()


def embed_query(text: str) -> list[float]:
    """Embed a single query text."""
    return get_model().encode(text, show_progress_bar=False, normalize_embeddings=True).tolist()
