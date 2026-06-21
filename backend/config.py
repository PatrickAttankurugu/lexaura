"""Application configuration using pydantic-settings."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    google_api_key: str = ""
    admin_api_key: str = ""
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    environment: str = "development"
    log_level: str = "INFO"
    llm_model: str = "gemini-2.5-flash"
    max_tokens: int = 2000
    temperature: float = 0.2
    static_dir: str = "./frontend"
    embedding_model: str = "all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    rerank_enabled: bool = True
    collection_name: str = "lexaura_regulations"
    vector_size: int = 384
    chunk_size: int = 800
    chunk_overlap: int = 150
    top_k: int = 5
    # Groundedness threshold: a claim is "verified" when its best supporting source
    # similarity meets this. Tuned for all-MiniLM-L6-v2 cosine on regulatory text.
    grounding_threshold: float = 0.45
    max_question_length: int = 500
    allowed_origins: str = "*"
    rate_limit_query: str = "30/minute"
    rate_limit_admin: str = "1/minute"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
