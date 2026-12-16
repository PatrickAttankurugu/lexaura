"""Validate an uploaded file and extract its text page by page.

Three formats are accepted: PDF, DOCX and plain text (``.txt`` or ``.md``).
The extension and the file's own bytes must agree, so a renamed executable is
rejected before any parser touches it. Everything here is pure Python plus
PyMuPDF, with no model, so it is unit tested directly.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree

from backend.ingestion.chunker import Page

ALLOWED_EXTENSIONS = {".pdf": "pdf", ".docx": "docx", ".txt": "text", ".md": "text"}

# A DOCX is a zip archive. These bound what one upload can make the server
# decompress, so a small archive cannot expand into gigabytes.
_DOCX_MAX_XML_BYTES = 25 * 1024 * 1024
_DOCX_MAX_RATIO = 200

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MIN_TEXT_CHARS = 20
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9 ._()+-]")


class UploadError(Exception):
    """An upload that cannot be accepted. ``status_code`` is the HTTP status to return."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def clean_filename(filename: str) -> str:
    """A display-safe file name: no path, no control or markup characters, at most 120 characters."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = _SAFE_NAME_RE.sub("_", name)
    return name[:120] or "document"


def detect_kind(filename: str, data: bytes) -> str:
    """Return ``pdf``, ``docx`` or ``text``, or raise :class:`UploadError`.

    The extension decides what the file claims to be; the leading bytes must
    confirm it.
    """
    name = filename.lower()
    ext = name[name.rfind(".") :] if "." in name else ""
    kind = ALLOWED_EXTENSIONS.get(ext)
    if kind is None:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise UploadError(f"Unsupported file type '{ext or 'none'}'. Allowed: {allowed}.", 415)
    if not data:
        raise UploadError("The file is empty.")
    if kind == "pdf" and not data.startswith(b"%PDF-"):
        raise UploadError("The file has a .pdf name but is not a PDF.", 415)
    if kind == "docx" and not data.startswith(b"PK\x03\x04"):
        raise UploadError("The file has a .docx name but is not a Word document.", 415)
    if kind == "text" and b"\x00" in data[:8192]:
        raise UploadError("The file has a text name but contains binary data.", 415)
    return kind


def _pdf_pages(data: bytes, max_pages: int) -> list[Page]:
    import pymupdf

    try:
        doc = pymupdf.open(stream=io.BytesIO(data), filetype="pdf")
    except Exception as e:  # noqa: BLE001 - any parser failure is a bad upload
        raise UploadError("The PDF could not be read.") from e
    with doc:
        if doc.needs_pass:
            raise UploadError("The PDF is password protected.")
        if doc.page_count > max_pages:
            raise UploadError(f"The PDF has {doc.page_count} pages; the limit is {max_pages}.", 413)
        return [Page(number=i, text=page.get_text()) for i, page in enumerate(doc, start=1)]


def _docx_pages(data: bytes) -> list[Page]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise UploadError("The Word document could not be read.") from e
    with archive:
        try:
            info = archive.getinfo("word/document.xml")
        except KeyError as e:
            raise UploadError("The file is a zip archive but not a Word document.") from e
        if info.file_size > _DOCX_MAX_XML_BYTES or info.file_size > max(info.compress_size, 1) * _DOCX_MAX_RATIO:
            raise UploadError("The Word document expands to more text than this demo accepts.", 413)
        xml = archive.read(info)
    # Word never writes a DTD. Refusing one rules out entity-expansion attacks.
    if b"<!DOCTYPE" in xml[:4096].upper() or b"<!ENTITY" in xml.upper():
        raise UploadError("The Word document contains a DTD, which is not accepted.")
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as e:
        raise UploadError("The Word document's text could not be parsed.") from e
    paragraphs = []
    for para in root.iter(f"{_W_NS}p"):
        text = "".join(node.text or "" for node in para.iter(f"{_W_NS}t")).strip()
        if text:
            paragraphs.append(text)
    # Word files have no fixed pages, so citations carry no page number.
    return [Page(number=None, text="\n\n".join(paragraphs))]


def _text_pages(data: bytes) -> list[Page]:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return [Page(number=None, text=data.decode(encoding))]
        except UnicodeDecodeError:
            continue
    raise UploadError("The text file is not UTF-8 or Windows-1252 encoded.")


def extract_pages(filename: str, data: bytes, max_pages: int) -> tuple[str, list[Page]]:
    """Validate the upload and return ``(kind, pages)``. Raises :class:`UploadError`."""
    kind = detect_kind(filename, data)
    if kind == "pdf":
        pages = _pdf_pages(data, max_pages)
    elif kind == "docx":
        pages = _docx_pages(data)
    else:
        pages = _text_pages(data)
    if sum(len(p.text.strip()) for p in pages) < _MIN_TEXT_CHARS:
        hint = " It may be a scanned image; this demo does not run OCR on uploads." if kind == "pdf" else ""
        raise UploadError("No readable text was found in the file." + hint)
    return kind, pages
