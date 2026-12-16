"""FastMCP server exposing LEXAURA as MCP tools.

Any MCP client (Claude Desktop, Cursor and others) can ask LEXAURA a compliance
question and get the same cited, verified answer the web app produces: this
server calls the shared pipeline, not a separate code path.

Run with: fastmcp run backend/mcp_server.py
Dev mode: fastmcp dev backend/mcp_server.py
"""

import sys
from pathlib import Path

# Ensure the project root is importable when launched by an MCP client.
sys.path.insert(0, str(Path(__file__).parent.parent))

from fastmcp import FastMCP  # noqa: E402

from backend.config import settings  # noqa: E402
from backend.generation.llm_provider import active_model_name  # noqa: E402
from backend.pipeline import answer_question  # noqa: E402
from backend.retrieval.retriever import VALID_JURISDICTIONS, retrieve  # noqa: E402
from backend.retrieval.vector_store import get_corpus_stats  # noqa: E402
from backend.utils.logger import get_logger, setup_logging  # noqa: E402

setup_logging()
logger = get_logger("mcp_server")

mcp = FastMCP(
    "LEXAURA",
    instructions=(
        "Grounded question answering over African financial regulation: Nigeria (CBN, NFIU), "
        "Ghana (Bank of Ghana, FIC), Kenya (CBK, POCAMLA), South Africa (FIC Act, SARB) and the "
        "FATF standards. Answers cite numbered passages and report how many claims were verified "
        "against them. If LEXAURA says it is not answering, the corpus does not cover the question."
    ),
)


def _locator(source: dict) -> str:
    parts = [p for p in (source.get("section"), f"p. {source['page']}" if source.get("page") else None) if p]
    return f" ({', '.join(parts)})" if parts else ""


@mcp.tool()
async def query_regulations(question: str, jurisdiction: str = "all", top_k: int = 5) -> str:
    """Ask a compliance question about African financial regulation.

    Returns an answer with [n] citations, the numbered source passages, and a
    grounding summary (how many of the answer's claims the passages support).

    Args:
        question: The compliance question, for example "What are CBN KYC requirements?"
        jurisdiction: "all", "nigeria", "ghana", "kenya", "south_africa" or "international"
        top_k: Number of passages to retrieve (1-20, default 5)
    """
    jurisdiction = jurisdiction.lower()
    if jurisdiction not in VALID_JURISDICTIONS:
        return f"Unknown jurisdiction '{jurisdiction}'. Use one of: {', '.join(sorted(VALID_JURISDICTIONS))}."
    result = await answer_question(question[:500], jurisdiction, max(1, min(top_k, 20)))
    if not result["sources"]:
        return "No documents are indexed for this jurisdiction. Run the ingestion pipeline first."

    lines = [result["answer"], "", "---", f"Answer mode: {result['answer_mode']}"]
    if result.get("notice"):
        lines.append(f"Note: {result['notice']}")
    grounding = result.get("grounding")
    if grounding and grounding["total_claims"]:
        lines.append(
            f"Grounding: {grounding['verified_claims']} of {grounding['total_claims']} claims supported, "
            f"{grounding['partial_claims']} partial, {grounding['unsupported_claims']} unsupported "
            f"(score {grounding['score']:.2f})."
        )
        flagged = [c for c in grounding["claims"] if c["status"] != "supported"]
        for claim in flagged[:5]:
            reason = f"figure not in sources: {', '.join(claim['missing_figures'])}" if claim["missing_figures"] else "no supporting passage"
            lines.append(f"  - {claim['status'].upper()}: {claim['claim'][:160]} ({reason})")
    lines.append("")
    lines.append("Sources:")
    for number, source in enumerate(result["sources"], start=1):
        tag = "" if source["provenance"] == "official_document" else " [synthetic summary]"
        lines.append(
            f"[{number}] {source['title']} ({source['country']}, {source['year']}){_locator(source)}{tag}"
            f" relevance {source['relevance_score']:.2f}"
        )
    return "\n".join(lines)


@mcp.tool()
def search_passages(query: str, jurisdiction: str = "all", top_k: int = 5) -> str:
    """Retrieve the most relevant regulatory passages without generating an answer.

    Use this when you want the source text itself. Runs the same hybrid
    retrieval and reranking as query_regulations.

    Args:
        query: What to search for.
        jurisdiction: "all", "nigeria", "ghana", "kenya", "south_africa" or "international"
        top_k: Number of passages (1-20, default 5)
    """
    jurisdiction = jurisdiction.lower()
    if jurisdiction not in VALID_JURISDICTIONS:
        return f"Unknown jurisdiction '{jurisdiction}'. Use one of: {', '.join(sorted(VALID_JURISDICTIONS))}."
    sources = retrieve(query[:500], jurisdiction, max(1, min(top_k, 20)))
    if not sources:
        return "No passages found."
    blocks = []
    for number, s in enumerate(sources, start=1):
        locator = _locator({"section": s.get("section"), "page": s.get("page")})
        blocks.append(
            f"[{number}] {s['source_title']} ({s['country']}, {s['year']}){locator} "
            f"relevance {s['relevance_score']:.2f}\n{s['text']}"
        )
    return "\n\n".join(blocks)


@mcp.tool()
def list_documents() -> str:
    """List every indexed regulatory document with its chunk count and provenance."""
    try:
        stats = get_corpus_stats()
    except Exception as e:
        return f"Could not read the document index: {e}"
    if not stats["documents"]:
        return "No documents indexed yet. Run the ingestion pipeline first."
    lines = [
        f"{stats['documents']} documents, {stats['chunks']} chunks "
        f"({stats['official_documents']} official, {stats['synthetic_documents']} synthetic summaries):",
        "",
    ]
    for d in stats["items"]:
        tag = "official" if d["provenance"] == "official_document" else "synthetic summary"
        lines.append(f"- {d['title']} | {d['body']} | {d['country']}, {d['year']} | {d['chunk_count']} chunks | {tag}")
    return "\n".join(lines)


@mcp.tool()
def health_check() -> str:
    """Report system status: corpus size, models and vector store."""
    try:
        stats = get_corpus_stats()
        return (
            f"Status: OK\n"
            f"Corpus: {stats['documents']} documents, {stats['chunks']} chunks\n"
            f"LLM: {active_model_name()}\n"
            f"Retrieval: {settings.retrieval_mode}, reranker "
            f"{settings.reranker_model if settings.rerank_enabled else 'off'}\n"
            f"Embedding model: {settings.embedding_model}"
        )
    except Exception as e:
        return f"Status: ERROR\nCannot reach the vector store: {e}"


if __name__ == "__main__":
    mcp.run()
