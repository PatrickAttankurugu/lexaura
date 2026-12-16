"""Application configuration using pydantic-settings."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # --- Secrets ---
    google_api_key: str = ""
    # Admin endpoints are disabled entirely while this is empty (fail closed).
    admin_api_key: str = ""

    # --- Vector store ---
    # Set QDRANT_PATH to run Qdrant embedded (on-disk, no server, no Docker).
    # When empty, the app connects to a Qdrant server at QDRANT_HOST:QDRANT_PORT.
    qdrant_path: str = ""
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    collection_name: str = "lexaura_regulations"
    vector_size: int = 384

    # --- Runtime ---
    environment: str = "development"
    log_level: str = "INFO"
    static_dir: str = "./frontend"
    allowed_origins: str = "*"
    # Trust X-Forwarded-For for the client IP (set true behind nginx or a proxy).
    trust_proxy: bool = False
    rate_limit_query: str = "30/minute"
    rate_limit_admin: str = "1/minute"
    max_question_length: int = 500

    # --- Models ---
    # "gemini" (Google API, needs GOOGLE_API_KEY) or "ollama" (a local model
    # served by Ollama: free, no key, slower on a CPU).
    llm_provider: str = "gemini"
    llm_model: str = "gemini-2.5-flash"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:4b"
    max_tokens: int = 2000
    temperature: float = 0.1
    llm_timeout_s: float = 45.0
    embedding_model: str = "all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # --- Ingestion ---
    # Chunk sizes are in characters (roughly 4 characters per token).
    chunk_size: int = 900
    chunk_overlap: int = 150
    # Below this many points the collection is treated as not ingested.
    min_points_ready: int = 50
    # Skip network downloads at ingestion (local PDFs and fallback text only).
    ingest_offline: bool = False

    # --- Retrieval ---
    top_k: int = 5
    # "hybrid" (dense + BM25, fused), "dense" or "bm25".
    retrieval_mode: str = "hybrid"
    rerank_enabled: bool = True
    # Candidates taken from each first-stage retriever before fusion.
    fetch_k: int = 30
    # Reciprocal Rank Fusion constant. 60 is the value from the original paper.
    rrf_k: int = 60
    # Abstain when the best reranked passage scores below this (0 disables).
    # Calibrated with `python scripts/evaluate.py --retrieval-only`: in-scope
    # questions score 0.90 or more, out-of-scope ones 0.06 or less (with one
    # known exception), so 0.3 sits well inside the gap.
    abstain_threshold: float = 0.3

    # --- Upload mode ---
    # Visitors can upload their own documents into a private, in-memory session
    # index. Nothing uploaded is written to disk, cached or shared between sessions.
    uploads_enabled: bool = True
    upload_max_file_bytes: int = 5 * 1024 * 1024
    upload_max_files: int = 5
    upload_max_pages: int = 300
    upload_max_chunks: int = 2500
    upload_max_sessions: int = 40
    upload_session_ttl_s: int = 3600
    rate_limit_upload: str = "10/minute"

    # --- Grounding ---
    # A claim is semantically supported when its best source similarity meets this.
    grounding_threshold: float = 0.45

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


settings = Settings()
