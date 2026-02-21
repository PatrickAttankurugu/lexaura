"""FastMCP server exposing LEXAURA regulatory intelligence as MCP tools.

Run with: fastmcp run backend/mcp_server.py
Or dev mode: fastmcp dev backend/mcp_server.py
"""

import sys
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))

from fastmcp import FastMCP

from backend.config import settings
from backend.generation.generator import (
    build_context,
    classify_query,
    generate_answer,
)
from backend.retrieval.retriever import retrieve
from backend.retrieval.vector_store import (
    ensure_collection,
    get_collection_count,
    get_qdrant_client,
)
from backend.utils.logger import get_logger, setup_logging

setup_logging()
logger = get_logger("mcp_server")

mcp = FastMCP(
    "LEXAURA",
    instructions=(
        "African Regulatory Intelligence Platform. "
        "Use these tools to query African financial regulations, "
        "covering Nigeria (CBN), Ghana (BoG), Kenya (CBK), "
        "South Africa (SARB/FICA), and FATF international standards."
    ),
)


@mcp.tool()
def query_regulations(
    question: str,
    jurisdiction: str = "all",
    top_k: int = 5,
) -> str:
    """Ask a compliance question about African financial regulations.

    Returns a detailed answer with regulatory citations covering AML/CFT,
    KYC, sanctions, PEP requirements, and more across African jurisdictions.

    Args:
        question: The compliance question (e.g. "What are CBN KYC requirements?")
        jurisdiction: Filter by country — "all", "nigeria", "ghana", "kenya", "south_africa", or "international"
        top_k: Number of source documents to retrieve (1-20, default 5)
    """
    sources = retrieve(question=question, jurisdiction=jurisdiction, top_k=top_k)
    if not sources:
        return "No relevant regulatory documents found for this query. Try broadening the jurisdiction filter or rephrasing your question."

    answer = generate_answer(question=question, sources=sources, jurisdiction=jurisdiction)
    category = classify_query(question)

    source_citations = "\n".join(
        f"- {s['source_title']} ({s['country']}, {s['year']}) — relevance: {s['relevance_score']}"
        for s in sources
    )

    return f"**Category:** {category}\n\n{answer}\n\n---\n**Sources:**\n{source_citations}"


@mcp.tool()
def list_documents() -> str:
    """List all indexed regulatory documents available in the knowledge base.

    Returns document titles, regulatory bodies, countries, and chunk counts.
    """
    try:
        client = get_qdrant_client()
        results = client.scroll(
            collection_name=settings.collection_name,
            limit=1000,
            with_payload=True,
            with_vectors=False,
        )

        docs: dict[str, dict] = {}
        for point in results[0]:
            payload = point.payload or {}
            title = payload.get("source_title", "Unknown")
            if title not in docs:
                docs[title] = {
                    "title": title,
                    "body": payload.get("regulatory_body", "Unknown"),
                    "country": payload.get("country", "Unknown"),
                    "year": payload.get("year", 0),
                    "category": payload.get("category", ""),
                    "chunks": 1,
                }
            else:
                docs[title]["chunks"] += 1

        if not docs:
            return "No documents indexed yet. Run the ingestion pipeline first."

        lines = [f"**Indexed Documents ({len(docs)}):**\n"]
        for d in docs.values():
            lines.append(
                f"- **{d['title']}** — {d['body']} ({d['country']}, {d['year']}) [{d['chunks']} chunks]"
            )
        return "\n".join(lines)

    except Exception as e:
        return f"Error listing documents: {e}"


@mcp.tool()
def health_check() -> str:
    """Check the health status of the LEXAURA system.

    Returns system status including document count, model info, and vector DB status.
    """
    try:
        client = get_qdrant_client()
        count = get_collection_count(client)
        return (
            f"Status: OK\n"
            f"Documents indexed: {count} chunks\n"
            f"LLM: Gemini 2.5 Flash\n"
            f"Vector DB: Qdrant ({settings.qdrant_host}:{settings.qdrant_port})\n"
            f"Embedding model: {settings.embedding_model}\n"
            f"Environment: {settings.environment}"
        )
    except Exception as e:
        return f"Status: ERROR\nCannot connect to Qdrant: {e}"


if __name__ == "__main__":
    mcp.run()
