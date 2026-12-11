from types import SimpleNamespace

import pytest
from pydantic import SecretStr

import expense_claim_agent.services.gemini_client as gemini_client_module
from expense_claim_agent.config import Settings
from expense_claim_agent.services import GeminiClient


def test_client_requires_an_api_key(monkeypatch):
    monkeypatch.setattr(
        gemini_client_module,
        "get_settings",
        lambda: Settings(gemini_api_key=None),
    )

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiClient()


def test_client_uses_configured_key_and_generates_content(monkeypatch):
    calls = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            calls["generate_content"] = kwargs
            return SimpleNamespace(text="Generated response")

    class FakeClient:
        def __init__(self, api_key):
            calls["api_key"] = api_key
            self.models = FakeModels()

    monkeypatch.setattr(
        gemini_client_module,
        "get_settings",
        lambda: Settings(gemini_api_key=SecretStr("test-api-key")),
    )
    monkeypatch.setattr(gemini_client_module.genai, "Client", FakeClient)

    client = GeminiClient(model="test-model")

    assert client.generate_content("Test prompt") == "Generated response"
    assert calls["api_key"] == "test-api-key"
    assert calls["generate_content"] == {
        "model": "test-model",
        "contents": "Test prompt",
    }


def test_client_reports_empty_response(monkeypatch):
    class FakeModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(text=None)

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr(gemini_client_module.genai, "Client", FakeClient)

    client = GeminiClient(api_key="test-api-key")

    with pytest.raises(RuntimeError, match="no text content"):
        client.generate_content("Test prompt")
