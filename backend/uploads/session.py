"""Session indexes for upload mode.

Each session holds the chunks, embeddings and a BM25 index of the documents
one visitor uploaded. It implements the retriever's ``SearchIndex`` protocol,
so an upload goes through exactly the same fusion, cross-encoder rerank,
abstention gate, cited generation and claim check as the regulatory corpus.

Isolation and limits:

* A session is addressed by a random 192-bit token. There is no listing
  endpoint, so one visitor cannot reach another's documents.
* Everything lives in process memory. Nothing is written to disk, to Qdrant or
  to the response cache, and a session is dropped after its TTL, on DELETE, or
  when the store is full and it is the least recently used.
* Per session: a cap on files, pages per PDF and total chunks. Per file: a
  byte cap enforced while the request body is read (see ``backend.main``).
"""

from __future__ import annotations

import operator
import secrets
import threading
import time
import uuid
from array import array
from collections import OrderedDict
from dataclasses import asdict, dataclass

from backend.config import settings
from backend.ingestion import embedder
from backend.ingestion.chunker import chunk_pages
from backend.retrieval.bm25 import BM25Index
from backend.uploads.parsing import UploadError, clean_filename, extract_pages
from backend.utils.logger import get_logger

logger = get_logger("uploads")

UPLOAD_PROVENANCE = "user_upload"


@dataclass
class UploadedDocument:
    """What the API reports about one uploaded file."""

    doc_id: str
    filename: str
    kind: str
    pages: int | None
    chunks: int
    size_bytes: int


def _dot(a: array, b: array) -> float:
    return sum(map(operator.mul, a, b))


class SessionIndex:
    """One visitor's uploaded documents, searchable dense and lexical."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.created_at = time.time()
        self.last_used = self.created_at
        self.documents: list[UploadedDocument] = []
        self._payloads: list[dict] = []
        # float32 arrays: about 1.5 KB per chunk at 384 dimensions.
        self._vectors: list[array] = []
        self._bm25 = BM25Index([])
        self._lock = threading.Lock()

    @property
    def chunk_count(self) -> int:
        return len(self._payloads)

    def add_document(self, filename: str, data: bytes) -> UploadedDocument:
        """Parse, chunk, embed and index one file. Raises :class:`UploadError`."""
        name = clean_filename(filename)
        with self._lock:
            if len(self.documents) >= settings.upload_max_files:
                raise UploadError(
                    f"This session already holds {settings.upload_max_files} documents, the limit. "
                    "Start a new session to upload more.",
                    409,
                )
            kind, pages = extract_pages(name, data, settings.upload_max_pages)
            doc_id = uuid.uuid4().hex[:12]
            metadata = {
                "source_title": name,
                "regulatory_body": "Uploaded document",
                "country": "Uploaded",
                "year": 0,
                "category": "",
                "url": "",
                "provenance": UPLOAD_PROVENANCE,
                "doc_id": doc_id,
            }
            chunks = chunk_pages(pages, metadata)
            if not chunks:
                raise UploadError("No readable text was found in the file.")
            if self.chunk_count + len(chunks) > settings.upload_max_chunks:
                raise UploadError(
                    f"This file would bring the session to {self.chunk_count + len(chunks)} passages; "
                    f"the limit is {settings.upload_max_chunks}.",
                    413,
                )
            vectors = embedder.embed_texts([c["text"] for c in chunks])
            for i, (chunk, vector) in enumerate(zip(chunks, vectors)):
                payload = {**chunk["metadata"], "text": chunk["text"], "id": f"{doc_id}-{i}"}
                self._payloads.append(payload)
                self._vectors.append(array("f", vector))
            self._bm25 = BM25Index(self._payloads)
            numbered = [p.number for p in pages if p.number is not None]
            doc = UploadedDocument(
                doc_id=doc_id,
                filename=name,
                kind=kind,
                pages=len(numbered) or None,
                chunks=len(chunks),
                size_bytes=len(data),
            )
            self.documents.append(doc)
        logger.info("upload_indexed", session=self.session_id[:6], kind=kind, chunks=doc.chunks, bytes=len(data))
        return doc

    # --- SearchIndex protocol ---------------------------------------------------

    def dense_search(self, question: str, country: str | None, limit: int) -> list[tuple[dict, str, float]]:
        with self._lock:
            payloads, vectors = list(self._payloads), list(self._vectors)
        if not payloads:
            return []
        query = array("f", embedder.embed_query(question))
        scored = sorted(
            ((i, _dot(query, v)) for i, v in enumerate(vectors)), key=lambda item: item[1], reverse=True
        )[:limit]
        return [(payloads[i], payloads[i]["id"], float(score)) for i, score in scored]

    def lexical_search(self, query: str, country: str | None, limit: int) -> list[tuple[dict, float]]:
        with self._lock:
            index = self._bm25
        return index.search(query, top_k=limit)

    def describe(self) -> dict:
        ttl = settings.upload_session_ttl_s
        return {
            "session_id": self.session_id,
            "expires_in_s": max(0, int(self.last_used + ttl - time.time())),
            "documents": [asdict(d) for d in self.documents],
            "chunks": self.chunk_count,
            "limits": upload_limits(),
        }


def upload_limits() -> dict:
    return {
        "max_file_bytes": settings.upload_max_file_bytes,
        "max_files": settings.upload_max_files,
        "max_pdf_pages": settings.upload_max_pages,
        "max_chunks": settings.upload_max_chunks,
        "allowed_extensions": [".pdf", ".docx", ".txt", ".md"],
        "session_ttl_s": settings.upload_session_ttl_s,
    }


class SessionStore:
    """Bounded, expiring map of session token to :class:`SessionIndex`."""

    def __init__(self) -> None:
        self._sessions: OrderedDict[str, SessionIndex] = OrderedDict()
        self._lock = threading.Lock()

    def _expired(self, session: SessionIndex, now: float) -> bool:
        return now - session.last_used > settings.upload_session_ttl_s

    def _sweep(self, now: float) -> None:
        for sid in [sid for sid, s in self._sessions.items() if self._expired(s, now)]:
            del self._sessions[sid]

    def create(self) -> SessionIndex:
        now = time.time()
        with self._lock:
            self._sweep(now)
            while len(self._sessions) >= settings.upload_max_sessions:
                evicted, _ = self._sessions.popitem(last=False)
                logger.info("upload_session_evicted", session=evicted[:6])
            session = SessionIndex(secrets.token_urlsafe(24))
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> SessionIndex | None:
        now = time.time()
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if self._expired(session, now):
                del self._sessions[session_id]
                return None
            session.last_used = now
            self._sessions.move_to_end(session_id)
            return session

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)


store = SessionStore()
