import pytest
from backend.shared import llm_client

@pytest.fixture(autouse=True)
def offline_llm_configuration(monkeypatch):
    monkeypatch.setattr(llm_client, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("BRIEFREADY_LLM_CACHE", "false")
    for key in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("BRIEFREADY_LLM_PROVIDERS", "gemini")
    monkeypatch.setattr(llm_client, "_COOLDOWN", {})
    monkeypatch.setattr(llm_client, "_LAST", None)
