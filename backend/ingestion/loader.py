"""Document loading from PDFs, web sources, and local files."""

import io
from pathlib import Path

import fitz
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from backend.utils.logger import get_logger

logger = get_logger("loader")

# Base directory for resolving local:// paths
_BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Browser-like headers — required by FATF and many government sites
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/pdf,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
async def download_pdf(url: str) -> bytes:
    """Download a PDF from a URL with retry logic and browser-like headers."""
    async with httpx.AsyncClient(
        timeout=60.0, follow_redirects=True, headers=_HEADERS
    ) as client:
        response = await client.get(url)
        response.raise_for_status()
        content_type = response.headers.get("content-type", "")
        if "html" in content_type.lower() and "pdf" not in content_type.lower():
            raise ValueError(f"Expected PDF but got {content_type}")
        return response.content


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=1, max=5))
async def download_html(url: str) -> str:
    """Download HTML content from a URL (for legislation portals)."""
    async with httpx.AsyncClient(
        timeout=30.0, follow_redirects=True, headers=_HEADERS
    ) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract text content from PDF bytes using PyMuPDF."""
    text_parts: list[str] = []
    with fitz.open(stream=io.BytesIO(pdf_bytes), filetype="pdf") as doc:
        for page in doc:
            text_parts.append(page.get_text())
    return "\n\n".join(text_parts)


def extract_text_from_html(html: str) -> str:
    """Extract readable text from HTML (simple tag stripping)."""
    import re
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def load_local_pdf(path: str) -> bytes:
    """Read a local PDF file. Path is relative to project root."""
    # Strip the local:// prefix
    rel_path = path.replace("local://", "")
    full_path = _BASE_DIR / rel_path
    if not full_path.exists():
        raise FileNotFoundError(f"Local PDF not found: {full_path}")
    return full_path.read_bytes()


async def load_document(url: str, title: str, doc_type: str = "pdf") -> str | None:
    """Load a document from URL, local path, or HTML and extract text.

    Args:
        url: The document URL or local:// path.
        title: Document title for logging.
        doc_type: Either "pdf" or "html".

    Returns:
        Extracted text or None if loading fails.
    """
    try:
        is_local = url.startswith("local://")
        logger.info(
            "loading_document",
            title=title,
            url=url,
            doc_type=doc_type,
            local=is_local,
        )

        if doc_type == "html":
            html = await download_html(url)
            text = extract_text_from_html(html)
        elif is_local:
            pdf_bytes = load_local_pdf(url)
            text = extract_text_from_pdf(pdf_bytes)
        else:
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
