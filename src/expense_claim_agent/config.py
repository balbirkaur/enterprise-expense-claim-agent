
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
    environment: Literal["development", "testing", "production"] = "development"
    debug: bool = True

    # LLM configuration
    
    # LLM configuration
    google_cloud_project: str
    google_cloud_location: str = "global"
    gemini_model: str = "gemini-3.5-flash"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    llm_model: str = "gpt-4.1-mini"
    embedding_model: str = "text-embedding-3-small"

    # Database and vector store
    database_url: str = "sqlite:///./data/expense_claims.db"
    chroma_persist_directory: str = "./data/chroma_db"

    # Workflow
    confidence_threshold: float = 0.85
    max_extraction_retries: int = 2


@lru_cache
def get_settings() -> Settings:
    """Return a cached application settings instance."""
    return Settings()

settings = Settings()
