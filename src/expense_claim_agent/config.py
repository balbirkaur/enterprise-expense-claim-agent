"""Centralized application configuration and environment variable management."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "Enterprise Expense Intelligence Platform"
    app_version: str = "1.0.0"
    policy_document_id: str = "POL-FIN-2026-04"
    environment: Literal["development", "testing", "production"] = "development"
    debug: bool = True
    log_level: str = "INFO"
    log_json: bool = False

    # API Security & Limits
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_key: SecretStr | None = None
    max_upload_size_mb: int = 15

    # LLM & Embeddings configuration
    google_cloud_project: str = ""
    google_cloud_location: str = "global"
    gemini_model: str = "gemini-3.5-flash"
    gemini_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    llm_model: str = "gpt-4.1-mini"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Database, storage, and vector store
    database_url: str = "sqlite:///./data/expense_claims.db"
    chroma_persist_directory: str = "./data/chroma"
    upload_directory: str = "./data/uploads"

    # Workflow & Governance thresholds
    confidence_threshold: float = 0.85
    max_extraction_retries: int = 2
    fuzzy_duplicate_threshold: float = 0.85
    submission_window_days: int = 30
    max_forfeiture_days: int = 60


@lru_cache
def get_settings() -> Settings:
    """Return a cached application settings instance."""
    return Settings()


settings = get_settings()
