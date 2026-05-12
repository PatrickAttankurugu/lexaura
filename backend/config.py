"""Application configuration using pydantic-settings."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    anthropic_api_key: str = ""
    admin_api_key: str = ""
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    environment: str = "development"
    log_level: str = "INFO"
    llm_model: str = "claude-haiku-4-5-20251001"
    max_tokens: int = 2000
    temperature: float = 0.2
    static_dir: str = "./frontend"
    embedding_model: str = "all-MiniLM-L6-v2"
    collection_name: str = "lexaura_regulations"
    vector_size: int = 384
    chunk_size: int = 800
    chunk_overlap: int = 150
    top_k: int = 5
    max_question_length: int = 500
    allowed_origins: str = "*"
    rate_limit_query: str = "30/minute"
    rate_limit_admin: str = "1/minute"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
