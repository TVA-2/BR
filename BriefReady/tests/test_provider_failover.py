"""Provider routing tests with mocked transport: no real keys or models."""
import pytest
from pydantic import BaseModel
from backend.shared import llm_client as llm


class Reply(BaseModel):
    message: str


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(llm, 'load_dotenv', lambda *a, **k: None)
    monkeypatch.setattr(llm, '_COOLDOWN', {})
    monkeypatch.setattr(llm, '_LAST', None)
    monkeypatch.setenv('BRIEFREADY_LLM_PROVIDERS', 'groq,gemini,ollama')
    monkeypatch.setenv('GROQ_API_KEY', 'dummy-groq-key')
    monkeypatch.setenv('GEMINI_API_KEY', 'dummy-gemini-key')
    monkeypatch.setenv('GEMINI_MODEL', 'dummy-model')
    monkeypatch.setenv('GROQ_MODEL', 'openai/gpt-oss-20b')
    monkeypatch.setenv('OLLAMA_MODEL', 'qwen2.5:7b')


def test_rate_limit_fails_over_and_cools_down(monkeypatch):
    calls = []
    def groq(*a):
        calls.append('groq')
        raise llm.ProviderError('Groq quota reached', 429)
    def gemini(*a):
        calls.append('gemini')
        return Reply(message='ok')
    monkeypatch.setattr(llm, '_groq', groq)
    monkeypatch.setattr(llm, '_gemini', gemini)
    assert llm.generate_structured('test', Reply).message == 'ok'
    assert llm.generate_structured('next', Reply).message == 'ok'
    assert calls == ['groq', 'gemini', 'gemini']
    assert llm.provider_status()['last_success']['provider'] == 'gemini'


def test_both_clouds_unavailable_use_local(monkeypatch):
    def fail(*a):
        raise llm.ProviderError('unavailable', 503)
    monkeypatch.setattr(llm, '_groq', fail)
    monkeypatch.setattr(llm, '_gemini', fail)
    monkeypatch.setattr(llm, '_ollama', lambda *a: Reply(message='local'))
    assert llm.generate_structured('test', Reply).message == 'local'
    assert llm.provider_status()['last_success']['provider'] == 'ollama'


def test_no_keys_skips_clouds(monkeypatch):
    monkeypatch.delenv('GROQ_API_KEY')
    monkeypatch.delenv('GEMINI_API_KEY')
    monkeypatch.setattr(llm, '_groq', lambda *a: pytest.fail('cloud called'))
    monkeypatch.setattr(llm, '_gemini', lambda *a: pytest.fail('cloud called'))
    monkeypatch.setattr(llm, '_ollama', lambda *a: Reply(message='local'))
    assert llm.generate_structured('test', Reply).message == 'local'


def test_ollama_only_never_calls_cloud(monkeypatch):
    monkeypatch.setenv('BRIEFREADY_LLM_PROVIDERS', 'ollama')
    monkeypatch.setattr(llm, '_groq', lambda *a: pytest.fail('cloud called'))
    monkeypatch.setattr(llm, '_gemini', lambda *a: pytest.fail('cloud called'))
    def post(url, body, provider, timeout, headers=None):
        assert url == 'http://127.0.0.1:11434/api/chat'
        assert headers is None and body['format'] == Reply.model_json_schema()
        assert body['stream'] is False
        return {'message': {'content': '{"message":"local"}'}}
    monkeypatch.setattr(llm, '_post', post)
    assert llm.generate_structured('test', Reply).message == 'local'


def test_groq_payload_and_pydantic_validation(monkeypatch):
    monkeypatch.setenv('BRIEFREADY_LLM_PROVIDERS', 'groq')
    def post(url, body, provider, timeout, headers=None):
        assert url == 'https://api.groq.com/openai/v1/chat/completions'
        assert headers['Authorization'] == 'Bearer dummy-groq-key'
        assert body['response_format']['json_schema']['schema'] == Reply.model_json_schema()
        return {'choices':[{'message':{'content':'{"wrong":"value"}'}}]}
    monkeypatch.setattr(llm, '_post', post)
    with pytest.raises(llm.LLMError, match='schema'):
        llm.generate_structured('test', Reply)


def test_all_providers_fail_no_fake_success(monkeypatch):
    def fail(*a):
        raise llm.ProviderError('unavailable', 503)
    for name in ('_groq','_gemini','_ollama'):
        monkeypatch.setattr(llm, name, fail)
    with pytest.raises(llm.LLMError, match='No configured AI provider'):
        llm.generate_structured('test', Reply)
    assert llm.provider_status()['last_success'] is None


def test_invalid_provider_configuration(monkeypatch):
    monkeypatch.setenv('BRIEFREADY_LLM_PROVIDERS', 'unknown')
    with pytest.raises(llm.LLMError, match='BRIEFREADY_LLM_PROVIDERS'):
        llm.generate_structured('test', Reply)


def test_status_does_not_expose_credentials():
    status = str(llm.provider_status())
    assert 'dummy-groq-key' not in status and 'dummy-gemini-key' not in status


def test_schema_failure_falls_back(monkeypatch):
    def fail(*a):
        raise llm.LLMError('output did not match schema')
    monkeypatch.setattr(llm, '_groq', fail)
    monkeypatch.setattr(llm, '_gemini', lambda *a: Reply(message='valid'))
    assert llm.generate_structured('test', Reply).message == 'valid'
