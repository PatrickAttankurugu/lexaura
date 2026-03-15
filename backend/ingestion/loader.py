"""Document loading from PDFs, web sources, and local files.

Supports three source types:
- Remote PDFs (https://) — downloaded with retry logic and browser headers
- Local PDFs (local://) — read from disk, with OCR text fallback for scanned docs
- Local pre-extracted text (local-text://) — read directly as UTF-8 text
- HTML pages — downloaded and stripped of tags

Many African regulatory PDFs are scanned images without a text layer.
When a local PDF yields no text, the loader automatically looks for a
companion `_ocr.txt` file containing pre-extracted OCR text.
"""

import io
import re
from pathlib import Path

import fitz
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from backend.utils.logger import get_logger

logger = get_logger("loader")

# Base directory for resolving local:// paths
_BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Browser-like headers — required by many government sites that block bots
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/pdf,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

# Domains with known SSL certificate issues — skip verification
_SSL_SKIP_DOMAINS = {"frc.go.ke"}


def _should_skip_ssl(url: str) -> bool:
    """Check if a URL's domain has known SSL issues."""
    for domain in _SSL_SKIP_DOMAINS:
        if domain in url:
            return True
    return False


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
async def download_pdf(url: str) -> bytes:
    """Download a PDF from a URL with retry logic and browser-like headers."""
    verify = not _should_skip_ssl(url)
    async with httpx.AsyncClient(
        timeout=60.0, follow_redirects=True, headers=_HEADERS, verify=verify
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
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _resolve_local_path(url: str) -> Path:
    """Resolve a local:// or local-text:// URL to an absolute path."""
    rel_path = url.replace("local-text://", "").replace("local://", "")
    return _BASE_DIR / rel_path


def load_local_pdf(path: str) -> bytes:
    """Read a local PDF file. Path is relative to project root."""
    full_path = _resolve_local_path(path)
    if not full_path.exists():
        raise FileNotFoundError(f"Local PDF not found: {full_path}")
    return full_path.read_bytes()


def _load_ocr_fallback(pdf_path: str) -> str | None:
    """Look for a pre-extracted OCR text file alongside a scanned PDF.

    For 'backend/data/pdfs/foo.pdf', checks for 'backend/data/pdfs/foo_ocr.txt'.
    """
    full_path = _resolve_local_path(pdf_path)
    ocr_path = full_path.with_name(full_path.stem + "_ocr.txt")
    if ocr_path.exists():
        text = ocr_path.read_text(encoding="utf-8")
        if len(text.strip()) > 100:
            logger.info("using_ocr_fallback", path=str(ocr_path), chars=len(text))
            return text
    return None


async def load_document(url: str, title: str, doc_type: str = "pdf") -> str | None:
    """Load a document from URL, local path, or HTML and extract text.

    Args:
        url: The document URL, local:// path, or local-text:// path.
        title: Document title for logging.
        doc_type: Either "pdf", "html", or "text".

    Returns:
        Extracted text or None if loading fails.
    """
    try:
        is_local = url.startswith("local://")
        is_local_text = url.startswith("local-text://")
        logger.info(
            "loading_document",
            title=title,
            url=url,
            doc_type=doc_type,
            local=is_local or is_local_text,
        )

        if is_local_text or doc_type == "text":
            # Pre-extracted text file (e.g. from OCR)
            full_path = _resolve_local_path(url)
            if not full_path.exists():
                raise FileNotFoundError(f"Local text file not found: {full_path}")
            text = full_path.read_text(encoding="utf-8")
        elif doc_type == "html":
            html = await download_html(url)
            text = extract_text_from_html(html)
        elif is_local:
            pdf_bytes = load_local_pdf(url)
            text = extract_text_from_pdf(pdf_bytes)
            # If PDF is scanned (no text layer), try OCR fallback
            if len(text.strip()) < 100:
                ocr_text = _load_ocr_fallback(url)
                if ocr_text:
                    text = ocr_text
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
