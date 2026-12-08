import pytest
from pydantic import BaseModel
from backend.shared import llm_client as llm
from backend.shared import response_cache

class Reply(BaseModel):
    message: str

@pytest.fixture
def cache_config(monkeypatch,tmp_path):
    monkeypatch.setenv('BRIEFREADY_LLM_CACHE','true')
    monkeypatch.setenv('BRIEFREADY_LLM_CACHE_PATH',str(tmp_path/'cache.sqlite'))
    monkeypatch.setenv('BRIEFREADY_LLM_PROVIDERS','groq')
    monkeypatch.setenv('GROQ_API_KEY','dummy')
    monkeypatch.setenv('GROQ_MODEL','model-a')

def test_exact_response_cache_survives_provider_outage(cache_config,monkeypatch):
    calls=[]
    def provider(*a):
        calls.append(1)
        return Reply(message='valid')
    monkeypatch.setattr(llm,'_groq',provider)
    assert llm.generate_structured('request',Reply).message=='valid'
    monkeypatch.setattr(llm,'_groq',lambda *a: pytest.fail('Cached request should not call provider'))
    assert llm.generate_structured('request',Reply).message=='valid'
    assert len(calls)==1

def test_cache_keys_include_schema_model_and_prompt(cache_config,monkeypatch):
    calls=[]
    def provider(prompt,schema):
        calls.append(prompt)
        return schema(message='valid')
    monkeypatch.setattr(llm,'_groq',provider)
    llm.generate_structured('A',Reply)
    llm.generate_structured('B',Reply)
    monkeypatch.setenv('GROQ_MODEL','model-b')
    llm.generate_structured('A',Reply)
    class Other(BaseModel):
        message: str
        extra: int=1
    llm.generate_structured('A',Other)
    assert calls==['A','B','A','A']

def test_cache_does_not_store_failure(cache_config,monkeypatch):
    def fail(*a):raise llm.ProviderError('Rate limit',429)
    monkeypatch.setattr(llm,'_groq',fail)
    with pytest.raises(llm.LLMError):llm.generate_structured('A',Reply)
    monkeypatch.setattr(llm,'_groq',lambda *a: Reply(message='recovered'))
    assert llm.generate_structured('A',Reply).message=='recovered'

def test_cache_expiration(cache_config,monkeypatch):
    key=response_cache.cache_key('A',Reply,[])
    response_cache.write(key,Reply(message='old'))
    now=response_cache.time.time()
    monkeypatch.setattr(response_cache.time,'time',lambda:now+86401)
    assert response_cache.read(key,Reply) is None

def test_openrouter_structured_and_fallback(monkeypatch):
    monkeypatch.setenv('BRIEFREADY_LLM_PROVIDERS','groq,openrouter')
    monkeypatch.setenv('GROQ_API_KEY','dummy')
    monkeypatch.setenv('OPENROUTER_API_KEY','dummy-router')
    monkeypatch.setenv('OPENROUTER_MODEL','example/main')
    monkeypatch.setenv('OPENROUTER_FALLBACK_MODELS','example/backup')
    def fail(*a):raise llm.ProviderError('Quota',429)
    monkeypatch.setattr(llm,'_groq',fail)
    def post(url,body,provider,timeout,headers=None):
        assert url=='https://openrouter.ai/api/v1/chat/completions'
        assert body['provider']['require_parameters'] is True
        assert body['models']==['example/main','example/backup']
        assert body['response_format']['json_schema']['schema']==Reply.model_json_schema()
        assert headers['Authorization']=='Bearer dummy-router'
        return {'choices':[{'message':{'content':'{"message":"ok"}'}}]}
    monkeypatch.setattr(llm,'_post',post)
    assert llm.generate_structured('A',Reply).message=='ok'
    assert llm.provider_status()['last_success']['provider']=='openrouter'
    assert 'dummy-router' not in str(llm.provider_status())

def test_stage_completion_limits(monkeypatch):
    from backend.orchestration.combined import CombinedResult
    from scripts.check_shared_llm import SmokeResponse
    assert llm._completion_budget(CombinedResult)==4096
    assert llm._completion_budget(SmokeResponse)==512
    monkeypatch.setenv('BRIEFREADY_MAX_COMPLETION_TOKENS','6000')
    assert llm._completion_budget(CombinedResult)==6000
