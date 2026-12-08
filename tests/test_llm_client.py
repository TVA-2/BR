"""Offline adapter tests with a fake SDK; no network, keys or quota required."""
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock
import pytest
from pydantic import BaseModel
from backend.shared import llm_client


@pytest.fixture(autouse=True)
def isolate_llm_tests(monkeypatch):
    monkeypatch.setattr(llm_client, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("BRIEFREADY_LLM_PROVIDERS", "gemini")
    monkeypatch.setattr(llm_client, "_COOLDOWN", {})
    monkeypatch.setattr(llm_client, "_LAST", None)


class Example(BaseModel):
    value: str


class FakeAPIError(Exception):
    def __init__(self, code):
        self.code = code


@pytest.fixture
def fake_sdk(monkeypatch):
    monkeypatch.setattr(llm_client, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    google = ModuleType("google")
    sdk = ModuleType("google.genai")
    client = MagicMock()
    sdk.Client = MagicMock(return_value=client)
    client.__enter__.return_value = client
    sdk.types = SimpleNamespace(HttpOptions=lambda **kw: kw,
                                HttpRetryOptions=lambda **kw: kw,
                                GenerateContentConfig=lambda **kw: kw)
    sdk.errors = SimpleNamespace(APIError=FakeAPIError)
    google.genai = sdk
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.genai", sdk)
    return client, sdk


def test_missing_key(fake_sdk, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(llm_client.LLMError, match="GEMINI_API_KEY"):
        llm_client.generate_structured("Test", Example)


def test_structured_response(fake_sdk):
    client, sdk = fake_sdk
    client.models.generate_content.return_value = SimpleNamespace(text='{"value":"ok"}')
    assert llm_client.generate_structured("Test", Example).value == "ok"
    kwargs = client.models.generate_content.call_args.kwargs
    assert kwargs["model"] == "test-model"
    assert kwargs["config"]["response_schema"] is Example
    assert sdk.Client.call_args.kwargs["http_options"]["timeout"] == 30000
    client.__exit__.assert_called_once()


def test_invalid_json(fake_sdk):
    client, _ = fake_sdk
    client.models.generate_content.return_value = SimpleNamespace(text='{"wrong":"ok"}')
    with pytest.raises(llm_client.LLMError, match="schema"):
        llm_client.generate_structured("Test", Example)


def test_503_is_not_a_fake_success(fake_sdk):
    client, _ = fake_sdk
    client.models.generate_content.side_effect = FakeAPIError(503)
    with pytest.raises(llm_client.LLMError, match="temporarily unavailable"):
        llm_client.generate_structured("Test", Example)

def test_missing_sdk_is_reported_as_safe_llm_error(monkeypatch):
    import builtins

    monkeypatch.setattr(llm_client, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    original_import = builtins.__import__

    def without_google(name, *args, **kwargs):
        if name == "google" or name.startswith("google.genai"):
            raise ImportError("simulated missing SDK")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_google)
    with pytest.raises(llm_client.LLMError, match="Google GenAI SDK is missing"):
        llm_client.generate_structured("Test", Example)
