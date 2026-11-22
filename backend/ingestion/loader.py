"""Document loading from PDFs, web sources, and local files.

Supports three source types:
- Remote PDFs (https://) - downloaded with retry logic and browser headers
- Local PDFs (local://) - read from disk, with OCR text fallback for scanned docs
- Local pre-extracted text (local-text://): read directly as UTF-8 text
- HTML pages - downloaded and stripped of tags

Many African regulatory PDFs are scanned images without a text layer.
When a local PDF yields no text, the loader automatically looks for a
companion `_ocr.txt` file containing pre-extracted OCR text.
"""

import io
import re
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymupdf
from tenacity import retry, stop_after_attempt, wait_exponential

from backend.config import settings
from backend.ingestion.chunker import Page
from backend.utils.logger import get_logger

logger = get_logger("loader")

# Base directory for resolving local:// paths
_BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Browser-like headers - required by many government sites that block bots
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/pdf,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

# Hosts with a known broken certificate chain. Verification is skipped for these
# exact hosts only (public regulatory PDFs, read-only, no credentials sent).
_SSL_SKIP_HOSTS = {"frc.go.ke", "www.frc.go.ke"}


def _should_skip_ssl(url: str) -> bool:
    """True when the URL's host is on the broken-certificate allowlist."""
    return (urlparse(url).hostname or "").lower() in _SSL_SKIP_HOSTS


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


_PAGE_SEPARATOR = "\n\n"


def extract_pages_from_pdf(pdf_bytes: bytes) -> list[Page]:
    """Extract text page by page so every chunk can cite its page number."""
    pages: list[Page] = []
    with pymupdf.open(stream=io.BytesIO(pdf_bytes), filetype="pdf") as doc:
        for number, page in enumerate(doc, start=1):
            pages.append(Page(number=number, text=page.get_text()))
    return pages


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract the full text of a PDF as one string."""
    return _PAGE_SEPARATOR.join(p.text for p in extract_pages_from_pdf(pdf_bytes))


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


def _total_chars(pages: list[Page]) -> int:
    return sum(len(p.text.strip()) for p in pages)


async def load_pages(url: str, title: str, doc_type: str = "pdf") -> list[Page] | None:
    """Load a document and return its text as pages.

    Args:
        url: An https:// URL, a local:// path or a local-text:// path.
        title: Document title for logging.
        doc_type: "pdf", "html" or "text".

    Returns:
        A list of pages, or None when the document cannot be loaded. PDF pages
        carry their page number; text, HTML and OCR sources are a single
        unnumbered page.
    """
    try:
        is_local = url.startswith("local://")
        is_local_text = url.startswith("local-text://")
        if settings.ingest_offline and not (is_local or is_local_text):
            logger.info("skipping_remote_document_offline", title=title)
            return None
        logger.info("loading_document", title=title, url=url, doc_type=doc_type)

        if is_local_text or doc_type == "text":
            full_path = _resolve_local_path(url)
            if not full_path.exists():
                raise FileNotFoundError(f"Local text file not found: {full_path}")
            pages = [Page(number=None, text=full_path.read_text(encoding="utf-8"))]
        elif doc_type == "html":
            pages = [Page(number=None, text=extract_text_from_html(await download_html(url)))]
        elif is_local:
            pages = extract_pages_from_pdf(load_local_pdf(url))
            # A scanned PDF has no text layer: use the pre-extracted OCR text.
            if _total_chars(pages) < 100:
                ocr_text = _load_ocr_fallback(url)
                if ocr_text:
                    pages = [Page(number=None, text=ocr_text)]
        else:
            pages = extract_pages_from_pdf(await download_pdf(url))

        chars = _total_chars(pages)
        if chars < 100:
            logger.warning("document_too_short", title=title, length=chars)
            return None

        logger.info("document_loaded", title=title, chars=chars, pages=len(pages))
        return pages
    except Exception as e:
        logger.error("document_load_failed", title=title, error=str(e))
        return None


async def load_document(url: str, title: str, doc_type: str = "pdf") -> str | None:
    """Load a document and return its text as one string (None on failure)."""
    pages = await load_pages(url, title, doc_type)
    if pages is None:
        return None
    return _PAGE_SEPARATOR.join(p.text for p in pages)
