"""Structure-aware chunking for regulatory documents.

Regulations are cited by page and section, so a chunk that has lost both cannot
be checked by a reader. This chunker keeps them:

1. Pages are joined into one text while their start offsets are remembered.
2. The text is cut into units (paragraphs, then sentences for long paragraphs,
   then hard windows as a last resort). Every unit keeps its character offsets.
3. Units are packed greedily into chunks of at most ``chunk_size`` characters,
   with trailing units repeated at the start of the next chunk for overlap.
4. Each chunk is tagged with the page it starts on and the nearest preceding
   structural heading ("Section 12", "Recommendation 10", "Part III").

Sizes are in characters. Everything here is pure Python with no model or
network dependency, so it is fully unit-tested.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from backend.config import settings
from backend.utils.logger import get_logger

logger = get_logger("chunker")

_PAGE_JOIN = "\n\n"
_MIN_CHUNK_CHARS = 40

# En dash and em dash, written as code points so the source stays ASCII.
_DASHES = chr(0x2013) + chr(0x2014)

_PARAGRAPH_RE = re.compile(r"\S(?:.*?\S)?(?=\n[ \t]*\n|\Z)", re.DOTALL)
_SENTENCE_END_RE = re.compile(r"(?<=[.;:?!])\s+")

# A structural heading at the start of a line: the keyword, a number (arabic or
# roman), then either the end of the line, punctuation, or a capitalised title.
# The "capitalised" rule rejects wrapped prose such as "Section 12 of the Act".
_HEADING_RE = re.compile(
    r"^[ \t]*("
    r"(?:INTERPRETIVE NOTE TO )?"
    r"(?:PART|Part|CHAPTER|Chapter|SECTION|Section|REGULATION|Regulation|"
    r"RECOMMENDATION|Recommendation|ARTICLE|Article|SCHEDULE|Schedule)"
    r"[ \t]+(?:\d{1,3}[A-Z]?|[IVXLC]{1,6})\b"
    r"(?:[ \t]*[:.\-" + _DASHES + r"][^\n]{0,70}|[ \t]+[A-Z][^\n]{0,70})?"
    r")[ \t]*$",
    re.MULTILINE,
)


@dataclass(frozen=True)
class Page:
    """One page of extracted text. ``number`` is 1-based, or None when unknown."""

    number: int | None
    text: str


def _clean(text: str) -> str:
    """Normalise whitespace without destroying paragraph structure."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _split_long(text: str, start: int, limit: int) -> list[tuple[int, int]]:
    """Split one over-long span into sentence spans, then hard windows."""
    spans: list[tuple[int, int]] = []
    cursor = 0
    pieces: list[tuple[int, int]] = []
    for match in _SENTENCE_END_RE.finditer(text):
        pieces.append((cursor, match.start()))
        cursor = match.end()
    pieces.append((cursor, len(text)))

    for s, e in pieces:
        if e - s <= limit:
            if e > s:
                spans.append((start + s, start + e))
            continue
        # No sentence boundary inside the limit: cut on whitespace windows.
        pos = s
        while e - pos > limit:
            cut = text.rfind(" ", pos, pos + limit)
            if cut <= pos:
                cut = pos + limit
            spans.append((start + pos, start + cut))
            pos = cut + 1 if text[cut:cut + 1] == " " else cut
        if e > pos:
            spans.append((start + pos, start + e))
    return spans


def split_units(text: str, limit: int) -> list[tuple[int, int]]:
    """Cut text into (start, end) unit spans, none longer than ``limit``."""
    units: list[tuple[int, int]] = []
    for match in _PARAGRAPH_RE.finditer(text):
        s, e = match.start(), match.end()
        if e - s <= limit:
            units.append((s, e))
        else:
            units.extend(_split_long(text[s:e], s, limit))
    return units


def pack_units(
    units: list[tuple[int, int]], chunk_size: int, chunk_overlap: int
) -> list[tuple[int, int]]:
    """Greedily pack unit spans into chunk spans with unit-level overlap."""
    chunks: list[tuple[int, int]] = []
    current: list[tuple[int, int]] = []

    def flush() -> None:
        if current:
            chunks.append((current[0][0], current[-1][1]))

    for unit in units:
        if current and unit[1] - current[0][0] > chunk_size:
            flush()
            # Carry trailing units into the next chunk, up to chunk_overlap chars.
            carried: list[tuple[int, int]] = []
            for prev in reversed(current):
                if current[-1][1] - prev[0] > chunk_overlap:
                    break
                carried.insert(0, prev)
            # Never carry so much that the new unit cannot fit.
            while carried and unit[1] - carried[0][0] > chunk_size:
                carried.pop(0)
            current = carried
        current.append(unit)
    flush()
    return chunks


_HEADING_ID_RE = re.compile(r"^((?:INTERPRETIVE NOTE TO )?[A-Za-z]+\s+(?:\d{1,3}[A-Z]?|[IVXLC]{1,6}))")


def find_headings(text: str, short: bool = False) -> list[tuple[int, str]]:
    """Return (offset, label) for every structural heading, in document order.

    With ``short`` only the identifier is kept ("Part V", not the title after
    it). OCR text needs this: the title words are often misread, and a garbled
    section name is worse than a bare one.
    """
    headings: list[tuple[int, str]] = []
    for match in _HEADING_RE.finditer(text):
        label = re.sub(r"\s+", " ", match.group(1)).strip(" .:-" + _DASHES)
        if short:
            ident = _HEADING_ID_RE.match(label)
            label = ident.group(1) if ident else label
        headings.append((match.start(1), label[:90]))
    return headings


def chunk_pages(
    pages: list[Page],
    metadata: dict,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    short_headings: bool = False,
) -> list[dict]:
    """Split a paged document into chunks carrying page and section metadata.

    Returns a list of ``{"text", "metadata"}`` dicts. Chunk metadata adds
    ``chunk_index``, ``total_chunks``, ``page`` and ``section`` to ``metadata``.
    """
    chunk_size = chunk_size or settings.chunk_size
    chunk_overlap = settings.chunk_overlap if chunk_overlap is None else chunk_overlap

    page_starts: list[int] = []
    page_numbers: list[int | None] = []
    parts: list[str] = []
    offset = 0
    for page in pages:
        cleaned = _clean(page.text)
        if not cleaned:
            continue
        page_starts.append(offset)
        page_numbers.append(page.number)
        parts.append(cleaned)
        offset += len(cleaned) + len(_PAGE_JOIN)
    full_text = _PAGE_JOIN.join(parts)
    if not full_text:
        return []

    headings = find_headings(full_text, short=short_headings)
    heading_offsets = [h[0] for h in headings]

    spans = pack_units(split_units(full_text, chunk_size), chunk_size, chunk_overlap)
    texts: list[tuple[int, str]] = []
    for start, end in spans:
        chunk_text = full_text[start:end].strip()
        # Drop fragments (page numbers, stray headers) unless it is all there is.
        if len(chunk_text) >= _MIN_CHUNK_CHARS or len(spans) == 1:
            texts.append((start, chunk_text))

    result: list[dict] = []
    for index, (start, chunk_text) in enumerate(texts):
        page_idx = bisect.bisect_right(page_starts, start) - 1
        # A heading inside the first third of the chunk still describes it.
        lookahead = start + max(1, len(chunk_text) // 3)
        heading_idx = bisect.bisect_right(heading_offsets, lookahead) - 1
        result.append(
            {
                "text": chunk_text,
                "metadata": {
                    **metadata,
                    "chunk_index": index,
                    "total_chunks": len(texts),
                    "page": page_numbers[page_idx] if page_idx >= 0 else None,
                    "section": headings[heading_idx][1] if heading_idx >= 0 else None,
                },
            }
        )

    logger.info(
        "document_chunked",
        title=metadata.get("source_title", "unknown"),
        chunks=len(result),
        pages=len(parts),
    )
    return result


def chunk_document(text: str, metadata: dict) -> list[dict]:
    """Split unpaged text into chunks (page is None on every chunk)."""
    return chunk_pages([Page(number=None, text=text)], metadata)
