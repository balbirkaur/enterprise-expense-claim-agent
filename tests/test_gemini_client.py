from types import SimpleNamespace

import expense_claim_agent.services.gemini_client as gemini_client_module


def test_gemini_connection_uses_configured_model(monkeypatch):
    calls = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            calls["generate_content"] = kwargs
            return SimpleNamespace(text="Vertex AI connection successful")

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(gemini_client_module, "client", FakeClient())
    monkeypatch.setattr(
        gemini_client_module,
        "settings",
        SimpleNamespace(gemini_model="test-model"),
    )

    assert gemini_client_module.test_gemini_connection() == (
        "Vertex AI connection successful"
    )
    assert calls["generate_content"] == {
        "model": "test-model",
        "contents": "Reply exactly: Vertex AI connection successful",
    }
