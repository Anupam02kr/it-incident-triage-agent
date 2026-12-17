"""Application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration read from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="Autonomous IT Incident Triage Agent")
    app_version: str = Field(default="1.0.0")
    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")

    # LLM Provider
    llm_provider: Literal["openai_compatible", "mock_deterministic"] = Field(
        default="mock_deterministic"
    )
    llm_api_key: str = Field(default="")
    llm_base_url: str = Field(default="https://api.openai.com/v1")
    llm_model: str = Field(default="gpt-4o-mini")
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)

    # Embeddings & ChromaDB
    embedding_provider: Literal["local_hash", "openai_compatible"] = Field(
        default="local_hash"
    )
    embedding_model: str = Field(default="text-embedding-3-small")
    chroma_persist_dir: str = Field(default="./data/chroma_db")
    chroma_collection_name: str = Field(default="it_runbooks")
    runbook_source_dir: str = Field(default="./data/runbooks")
    chunk_size: int = Field(default=600, ge=100, le=4000)
    chunk_overlap: int = Field(default=100, ge=0, le=1000)
    retrieval_top_k: int = Field(default=4, ge=1, le=20)

    # Mock Service Health API
    mock_api_base_url: str = Field(default="http://localhost:8001")
    allowed_services: str = Field(
        default="auth-service,payment-gateway,postgres-primary,api-gateway,notification-worker"
    )

    # Workflow & Safety Limits
    max_tool_calls: int = Field(default=4, ge=1, le=20)
    max_graph_iterations: int = Field(default=12, ge=2, le=30)
    request_timeout_seconds: float = Field(default=10.0, gt=0.1, le=120.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    max_response_bytes: int = Field(default=65536, ge=1024, le=1048576)
    cors_origins: str = Field(default="http://localhost:8501,http://127.0.0.1:8501")

    # Backend / UI
    backend_api_url: str = Field(default="http://localhost:8000")

    @field_validator("chunk_overlap")
    @classmethod
    def validate_overlap(cls, value: int, info) -> int:
        chunk_size = info.data.get("chunk_size", 600)
        if value >= chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        return value

    @property
    def allowed_services_set(self) -> set[str]:
        """Return normalized set of allowlisted service identifiers."""
        return {
            item.strip().lower()
            for item in self.allowed_services.split(",")
            if item.strip()
        }

    @property
    def cors_origins_list(self) -> list[str]:
        """Return list of allowed CORS origins."""
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
