
from google import genai

from expense_claim_agent.config import settings


def create_vertex_client():
    """Create a Gemini client authenticated through Google Cloud."""
    return genai.Client(
        vertexai=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )


client = create_vertex_client()


def test_gemini_connection():
    """Verify connectivity to Vertex AI."""
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents="Reply exactly: Vertex AI connection successful",
    )

    if not response.text:
        raise RuntimeError("Vertex AI returned no text content.")

    return response.text
