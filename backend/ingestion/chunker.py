"""Text splitting strategies for regulatory documents."""

from langchain_text_splitters import RecursiveCharacterTextSplitter

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("chunker")

SEPARATORS = [
    "\n\n\n",
    "\n\n",
    ".\n",
    ". ",
    "\n",
]


def create_splitter() -> RecursiveCharacterTextSplitter:
    """Create a text splitter configured for regulatory documents."""
    return RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        separators=SEPARATORS,
        length_function=len,
    )


def chunk_document(text: str, metadata: dict) -> list[dict]:
    """Split document text into chunks with metadata.

    Returns a list of dicts with 'text' and 'metadata' keys.
    """
    splitter = create_splitter()
    chunks = splitter.split_text(text)
    result = []
    for i, chunk_text in enumerate(chunks):
        chunk_meta = {
            **metadata,
            "chunk_index": i,
            "total_chunks": len(chunks),
        }
        result.append({"text": chunk_text, "metadata": chunk_meta})
    logger.info(
        "document_chunked",
        title=metadata.get("source_title", "unknown"),
        chunks=len(chunks),
    )
    return result
