"""Resilient Gemini / Vertex AI client management."""

from __future__ import annotations

from typing import Any

from google import genai

from expense_claim_agent.config import settings
from expense_claim_agent.observability import get_logger

logger = get_logger("services.gemini_client")


def create_vertex_client() -> genai.Client:
    """Create a Gemini client authenticated through Google Cloud or API key."""
    if settings.google_cloud_project:
        return genai.Client(
            vertexai=True,
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
        )
    if settings.gemini_api_key and settings.gemini_api_key.get_secret_value():
        return genai.Client(api_key=settings.gemini_api_key.get_secret_value())
    return genai.Client(
        vertexai=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )


class _LazyClientProxy:
    """Lazily initializes the underlying genai.Client on first attribute access."""

    def __init__(self) -> None:
        self._instance: genai.Client | None = None

    def _get(self) -> genai.Client:
        if self._instance is None:
            self._instance = create_vertex_client()
        return self._instance

    def __getattr__(self, item: str) -> Any:
        return getattr(self._get(), item)


def _init_default_client() -> genai.Client | _LazyClientProxy:
    try:
        if settings.google_cloud_project or (
            settings.gemini_api_key and settings.gemini_api_key.get_secret_value()
        ):
            return create_vertex_client()
    except Exception as exc:
        logger.warning(f"Deferred Gemini client initialization until first call: {exc}")
    return _LazyClientProxy()


client: Any = _init_default_client()


def test_gemini_connection() -> str:
    """Verify connectivity to Vertex AI / Gemini."""
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents="Reply exactly: Vertex AI connection successful",
    )

    if not response.text:
        raise RuntimeError("Vertex AI returned no text content.")

    return response.text
