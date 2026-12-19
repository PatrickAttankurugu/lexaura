"""Application configuration using pydantic-settings."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # --- Secrets ---
    anthropic_api_key: str = ""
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
    # Extra per-IP limits on the endpoints that can call the LLM (query, stream,
    # compare, session query). Several limits are separated by ";". Empty disables.
    rate_limit_llm: str = "10/minute;100/day"
    # Server-wide cap on LLM calls per UTC day, so strangers cannot run up the
    # bill on a public demo. Cached answers and abstentions make no LLM call and
    # do not count. 0 disables the cap. When it is reached, answers fall back to
    # quoted passages and comparison returns 429 until midnight UTC.
    llm_daily_cap: int = 500
    rate_limit_admin: str = "1/minute"
    max_question_length: int = 500

    # --- Models ---
    # "anthropic" (Claude, needs ANTHROPIC_API_KEY; the default), "gemini"
    # (Google API, needs GOOGLE_API_KEY) or "ollama" (a local model served by
    # Ollama: free, no key, slower on a CPU).
    llm_provider: str = "anthropic"
    anthropic_model: str = "claude-sonnet-5-5"
    # Effort for Claude ("low", "medium", "high", "xhigh", "max"). Answers are
    # extraction from supplied passages, so the default keeps thinking short.
    anthropic_effort: str = "low"
    # "adaptive" lets Claude decide how much to think. "off" sends
    # thinking={"type": "between_tools"}, which only claude-sonnet-5-5 accepts.
    anthropic_thinking: str = "adaptive"
    # Server-side refusal fallback ("default" or "off"). With "default" a
    # policy decline is re-run on a fallback model inside the same call.
    anthropic_fallbacks: str = "default"
    # Claude counts thinking tokens against max_tokens, so it gets more room.
    anthropic_max_tokens: int = 8000
    # Optional separate model for the evaluation judge (empty = the generator's).
    judge_model: str = ""
    # Gemini model, used when LLM_PROVIDER=gemini.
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
    # The corpus holds 13 hand-written summaries (provenance "synthetic_fallback")
    # beside the official instruments. False keeps them out of retrieval, so
    # answers and the claim check rest on official text only.
    include_synthetic: bool = True
    # Fused candidates the cross-encoder rereads. Its cost is linear in this.
    rerank_pool: int = 20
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
