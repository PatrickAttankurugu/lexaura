"""Document loading from PDFs and web sources."""

import io

import fitz
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from backend.utils.logger import get_logger

logger = get_logger("loader")


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
async def download_pdf(url: str) -> bytes:
    """Download a PDF from a URL with retry logic."""
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.content


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract text content from PDF bytes using PyMuPDF."""
    text_parts: list[str] = []
    with fitz.open(stream=io.BytesIO(pdf_bytes), filetype="pdf") as doc:
        for page in doc:
            text_parts.append(page.get_text())
    return "\n\n".join(text_parts)


async def load_document(url: str, title: str) -> str | None:
    """Load a document from URL and extract text.

    Returns extracted text or None if loading fails.
    """
    try:
        logger.info("downloading_document", title=title, url=url)
        pdf_bytes = await download_pdf(url)
        text = extract_text_from_pdf(pdf_bytes)
        if len(text.strip()) < 100:
            logger.warning("document_too_short", title=title, length=len(text))
            return None
        logger.info("document_loaded", title=title, chars=len(text))
        return text
    except Exception as e:
        logger.error("document_load_failed", title=title, error=str(e))
        return None
