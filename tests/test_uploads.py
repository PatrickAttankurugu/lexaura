"""Upload mode: file validation, text extraction, session isolation, limits and the API.

The embedding model is the deterministic fake from conftest and the
cross-encoder is replaced with a word-overlap fake, so nothing here loads a
model or touches Qdrant.
"""

import io
import time
import zipfile
from unittest.mock import AsyncMock, patch

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.config import settings
from backend.generation.llm_provider import LLMResult
from backend.generation.prompts import UPLOAD_SYSTEM_PROMPT
from backend.retrieval.retriever import retrieve_full
from backend.uploads import session as session_module
from backend.uploads.parsing import UploadError, clean_filename, detect_kind, extract_pages
from backend.uploads.session import SessionIndex, SessionStore

POLICY = (
    "Acme Microfinance onboarding policy.\n\n"
    "Section 1 Scope. This policy applies to every branch and agent of Acme Microfinance.\n\n"
    "Section 2 Customer identification. Staff must verify a customer's national identity card before "
    "opening a savings account. A utility bill dated within three months is accepted as proof of address.\n\n"
    "Section 3 Escalation. Any cash deposit above GHS 50,000 is escalated to the compliance officer "
    "within 24 hours of the deposit."
)

GARDEN = (
    "Tomato growing guide.\n\n"
    "Tomatoes need six hours of direct sunlight each day. Water the soil, not the leaves, early in the morning. "
    "Stake the plants when they reach thirty centimetres so the stems do not break."
)


def make_docx(paragraphs: list[str], doctype: bool = False) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>'
    if doctype:
        xml = xml.replace("?>", '?><!DOCTYPE w:document [<!ENTITY x "boom">]>', 1)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def overlap_rerank(question, candidates, top_k):
    """Fake cross-encoder: share of question words found in the passage."""
    q = {w for w in question.lower().split() if len(w) > 3}
    out = []
    for c in candidates:
        words = set(c.get("text", "").lower().split())
        out.append(dict(c, rerank_score=round(len(q & words) / max(len(q), 1), 4)))
    out.sort(key=lambda c: c["rerank_score"], reverse=True)
    return out[:top_k]


@pytest.fixture(autouse=True)
def _fake_reranker(monkeypatch):
    import backend.retrieval.reranker as reranker_module

    monkeypatch.setattr(reranker_module, "rerank", overlap_rerank)


# --- parsing --------------------------------------------------------------------

def test_detect_kind_accepts_the_three_formats():
    assert detect_kind("a.pdf", b"%PDF-1.7 ...") == "pdf"
    assert detect_kind("a.DOCX", b"PK\x03\x04...") == "docx"
    assert detect_kind("notes.txt", b"hello") == "text"
    assert detect_kind("notes.md", b"# hello") == "text"


@pytest.mark.parametrize(
    "name,data,status",
    [
        ("tool.exe", b"MZ....", 415),
        ("noextension", b"hello", 415),
        ("fake.pdf", b"MZ not a pdf", 415),
        ("fake.docx", b"%PDF-1.4", 415),
        ("binary.txt", b"abc\x00def", 415),
        ("empty.txt", b"", 422),
    ],
)
def test_detect_kind_rejects_bad_files(name, data, status):
    with pytest.raises(UploadError) as err:
        detect_kind(name, data)
    assert err.value.status_code == status


def test_clean_filename_strips_paths_and_markup():
    assert clean_filename("C:\\Users\\x\\policy.pdf") == "policy.pdf"
    assert clean_filename("../../etc/passwd") == "passwd"
    assert "<" not in clean_filename("<script>a.txt")
    assert clean_filename("") == "document"


def test_extract_text_file():
    kind, pages = extract_pages("policy.txt", POLICY.encode(), max_pages=10)
    assert kind == "text" and "GHS 50,000" in pages[0].text and pages[0].number is None


def test_extract_cp1252_text_file():
    kind, pages = extract_pages("old.txt", "Caf\xe9 policy for customer identification.".encode("cp1252"), 10)
    assert "Caf\xe9" in pages[0].text


def test_extract_docx_paragraphs():
    kind, pages = extract_pages("policy.docx", make_docx(["First paragraph about identity.", "Second about escalation."]), 10)
    assert kind == "docx"
    assert "First paragraph about identity." in pages[0].text
    assert "Second about escalation." in pages[0].text


def test_docx_with_dtd_is_rejected():
    with pytest.raises(UploadError):
        extract_pages("evil.docx", make_docx(["text here that is long enough"], doctype=True), 10)


def test_zip_without_document_xml_is_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("readme.txt", "not word")
    with pytest.raises(UploadError):
        extract_pages("archive.docx", buf.getvalue(), 10)


def test_extract_pdf_keeps_page_numbers():
    kind, pages = extract_pages("p.pdf", make_pdf(["Page one text about identity.", "Page two about escalation."]), 10)
    assert kind == "pdf" and [p.number for p in pages] == [1, 2]
    assert "escalation" in pages[1].text


def test_pdf_page_limit():
    with pytest.raises(UploadError) as err:
        extract_pages("long.pdf", make_pdf(["a page of text"] * 3), max_pages=2)
    assert err.value.status_code == 413


def test_pdf_without_text_is_rejected():
    doc = pymupdf.open()
    doc.new_page()
    with pytest.raises(UploadError, match="scanned"):
        extract_pages("scan.pdf", doc.tobytes(), 10)


# --- session index --------------------------------------------------------------

def test_session_indexes_and_searches_its_documents():
    s = SessionIndex("t" * 24)
    doc = s.add_document("policy.txt", POLICY.encode())
    assert doc.kind == "text" and doc.chunks >= 1 and s.chunk_count == doc.chunks
    dense = s.dense_search("cash deposit escalated to the compliance officer", None, 3)
    lexical = s.lexical_search("cash deposit escalated compliance officer", None, 3)
    assert dense and lexical
    assert all(p["provenance"] == "user_upload" for p, _, _ in dense)
    assert "compliance officer" in lexical[0][0]["text"]


def test_retrieval_over_a_session_uses_only_that_session():
    mine, theirs = SessionIndex("a" * 24), SessionIndex("b" * 24)
    mine.add_document("policy.txt", POLICY.encode())
    theirs.add_document("garden.txt", GARDEN.encode())
    result = retrieve_full("When is a cash deposit escalated to the compliance officer?", "all", 3, index=mine)
    assert result.sources and all(s["source_title"] == "policy.txt" for s in result.sources)
    assert not result.abstain
    other = retrieve_full("When is a cash deposit escalated to the compliance officer?", "all", 3, index=theirs)
    assert all(s["source_title"] == "garden.txt" for s in other.sources)


def test_session_abstains_when_nothing_is_relevant():
    s = SessionIndex("c" * 24)
    s.add_document("garden.txt", GARDEN.encode())
    result = retrieve_full("What is the reporting threshold for wire transfers?", "all", 3, index=s)
    assert result.abstain


def test_session_file_limit(monkeypatch):
    monkeypatch.setattr(settings, "upload_max_files", 1)
    s = SessionIndex("d" * 24)
    s.add_document("one.txt", POLICY.encode())
    with pytest.raises(UploadError) as err:
        s.add_document("two.txt", GARDEN.encode())
    assert err.value.status_code == 409


def test_session_chunk_limit(monkeypatch):
    monkeypatch.setattr(settings, "upload_max_chunks", 1)
    s = SessionIndex("e" * 24)
    with pytest.raises(UploadError) as err:
        s.add_document("big.txt", ("A long paragraph about customer identification rules. " * 40 + "\n\n").encode() * 4)
    assert err.value.status_code == 413 and s.chunk_count == 0


def test_store_expires_sessions(monkeypatch):
    store = SessionStore()
    s = store.create()
    assert store.get(s.session_id) is s
    monkeypatch.setattr(settings, "upload_session_ttl_s", 10)
    real_time = time.time
    monkeypatch.setattr(session_module.time, "time", lambda: real_time() + 60)
    assert store.get(s.session_id) is None


def test_store_evicts_least_recently_used(monkeypatch):
    monkeypatch.setattr(settings, "upload_max_sessions", 2)
    store = SessionStore()
    first, second = store.create(), store.create()
    store.get(first.session_id)  # first is now the most recently used
    third = store.create()
    assert store.get(second.session_id) is None
    assert store.get(first.session_id) is first and store.get(third.session_id) is third


# --- API ------------------------------------------------------------------------

UPLOAD_ANSWER = (
    "**Direct Answer**\n"
    "Any cash deposit above GHS 50,000 is escalated to the compliance officer within 24 hours of the deposit [1].\n"
    "**Key References**\n"
    "- [1] policy.txt\n"
)


@pytest.fixture
def client(monkeypatch):
    import backend.main as main

    monkeypatch.setattr(main, "get_qdrant_client", lambda: object())
    monkeypatch.setattr(main, "get_collection_count", lambda client: 7000)
    monkeypatch.setattr(main, "_warm_models", lambda: None)
    monkeypatch.setattr("backend.pipeline.llm_configured", lambda: True)
    main.limiter.reset()
    main.upload_store.clear()
    main.ingestion_status.update(running=False, completed=True, error=None)
    with TestClient(main.app) as tc:
        yield tc


def _new_session(client) -> str:
    res = client.post("/api/sessions")
    assert res.status_code == 201
    body = res.json()
    assert body["documents"] == [] and body["limits"]["max_files"] == settings.upload_max_files
    return body["session_id"]


def _upload(client, sid, name, data):
    return client.post(f"/api/sessions/{sid}/documents", params={"filename": name}, content=data)


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, return_value=LLMResult(UPLOAD_ANSWER, 500, 60))
def test_upload_then_ask_with_citations(mock_gen, client):
    sid = _new_session(client)
    res = _upload(client, sid, "policy.txt", POLICY.encode())
    assert res.status_code == 201
    assert res.json()["documents"][0]["filename"] == "policy.txt"

    res = client.post(f"/api/sessions/{sid}/query", json={"question": "When is a cash deposit escalated to the compliance officer?"})
    assert res.status_code == 200
    data = res.json()
    assert data["answer_mode"] == "generated"
    assert data["jurisdiction_filter"] == "uploaded"
    assert data["sources"] and all(s["provenance"] == "user_upload" for s in data["sources"])
    assert data["grounding"]["total_claims"] >= 1
    assert data["citations"]["invalid_citations"] == []
    # The upload prompt, not the regulatory one, was used.
    assert mock_gen.call_args.args[3] == UPLOAD_SYSTEM_PROMPT


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock, return_value=LLMResult(UPLOAD_ANSWER))
def test_upload_query_is_never_cached(mock_gen, client):
    sid = _new_session(client)
    _upload(client, sid, "policy.txt", POLICY.encode())
    q = {"question": "When is a cash deposit escalated to the compliance officer?"}
    client.post(f"/api/sessions/{sid}/query", json=q)
    second = client.post(f"/api/sessions/{sid}/query", json=q).json()
    assert second["cached"] is False and mock_gen.call_count == 2


@patch("backend.pipeline.generate_answer", new_callable=AsyncMock)
def test_upload_query_abstains_without_llm_call(mock_gen, client):
    sid = _new_session(client)
    _upload(client, sid, "garden.txt", GARDEN.encode())
    data = client.post(f"/api/sessions/{sid}/query", json={"question": "What is the reporting threshold for wire transfers?"}).json()
    assert data["answer_mode"] == "abstained"
    assert "uploaded documents" in data["answer"]
    mock_gen.assert_not_called()


def test_upload_docx_and_pdf(client):
    sid = _new_session(client)
    assert _upload(client, sid, "a.docx", make_docx(["Customers must present identity documents at onboarding."])).status_code == 201
    res = _upload(client, sid, "b.pdf", make_pdf(["Escalation rules for large cash deposits."]))
    assert res.status_code == 201
    kinds = [d["kind"] for d in res.json()["documents"]]
    assert kinds == ["docx", "pdf"] and res.json()["documents"][1]["pages"] == 1


def test_upload_rejects_large_file(client, monkeypatch):
    monkeypatch.setattr(settings, "upload_max_file_bytes", 100)
    sid = _new_session(client)
    assert _upload(client, sid, "big.txt", b"x" * 101).status_code == 413


def test_upload_rejects_wrong_type(client):
    sid = _new_session(client)
    assert _upload(client, sid, "run.exe", b"MZ....").status_code == 415
    assert _upload(client, sid, "fake.pdf", b"not a pdf").status_code == 415


def test_unknown_or_malformed_session_is_404(client):
    assert client.get("/api/sessions/does-not-exist-123456").status_code == 404
    assert client.get("/api/sessions/bad!id").status_code == 404
    assert _upload(client, "x" * 32, "a.txt", b"hello world text").status_code == 404


def test_query_before_upload_is_409(client):
    sid = _new_session(client)
    assert client.post(f"/api/sessions/{sid}/query", json={"question": "anything"}).status_code == 409


def test_delete_session(client):
    sid = _new_session(client)
    _upload(client, sid, "policy.txt", POLICY.encode())
    assert client.delete(f"/api/sessions/{sid}").status_code == 204
    assert client.get(f"/api/sessions/{sid}").status_code == 404
    assert client.delete(f"/api/sessions/{sid}").status_code == 404


def test_sessions_are_isolated_over_the_api(client):
    a, b = _new_session(client), _new_session(client)
    _upload(client, a, "policy.txt", POLICY.encode())
    assert client.get(f"/api/sessions/{b}").json()["documents"] == []


def test_uploads_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(settings, "uploads_enabled", False)
    assert client.post("/api/sessions").status_code == 403
    assert client.get("/health").json()["uploads_enabled"] is False
