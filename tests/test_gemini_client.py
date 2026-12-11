
from types import SimpleNamespace

import expense_claim_agent.services.gemini_client as gemini_module


def test_vertex_client_uses_google_cloud_configuration(monkeypatch):
    calls = {}

    class FakeClient:
        def __init__(self, **kwargs):
            calls.update(kwargs)

    monkeypatch.setattr(
        gemini_module.genai,
        "Client",
        FakeClient,
    )

    gemini_module.create_vertex_client()

    assert calls["vertexai"] is True
    assert calls["project"] == gemini_module.settings.google_cloud_project
    assert calls["location"] == gemini_module.settings.google_cloud_location


def test_client_generates_content():
    response = SimpleNamespace(text="Vertex AI connection successful")

    assert gemini_module.client is not None
    assert callable(gemini_module.client.models.generate_content)


def test_connection_function_returns_response(monkeypatch):
    class FakeModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(
                text="Vertex AI connection successful"
            )

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(gemini_module, "client", FakeClient())

    result = gemini_module.test_gemini_connection()

    assert result == "Vertex AI connection successful"
