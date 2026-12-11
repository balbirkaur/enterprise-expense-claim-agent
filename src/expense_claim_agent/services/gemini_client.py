from google import genai

from expense_claim_agent.config import settings

client = genai.Client(
    vertexai=True,
    project=settings.google_cloud_project,
    location=settings.google_cloud_location,
)


def test_gemini_connection():
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents="Reply exactly: Vertex AI connection successful"
    )
    return response.text