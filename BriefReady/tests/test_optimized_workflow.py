from dataclasses import replace
from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest
from backend.main import create_app
from backend.orchestration.graph import live_engines, Workflow
from backend.orchestration.engine import ProjectService
from backend.orchestration.database import ProjectRepository
from backend.orchestration import combined
from backend.shared.schemas import ProjectState, Requirement, Decision
from backend.shared.llm_client import LLMError
from backend.requirement_engine import engine as p1
from backend.clarification_engine import engine as p2
from backend.decision_engine import ambiguity as p3

PROMPT = 'Build an event website. Maybe offer online payments. The launch date is undecided.'

def extraction():
    return p1.ExtractionResult(requirements=[p1.ExtractedRequirement(description='Event website', area='goal', status='confirmed', evidence='Build an event website.', polarity='include'), p1.ExtractedRequirement(description='Online payments', area='features', status='unclear', evidence='Maybe offer online payments.', polarity='undecided'), p1.ExtractedRequirement(description='Launch date', area='timeline', status='unclear', evidence='The launch date is undecided.', polarity='undecided')])

def response():
    return combined.CombinedResult.model_validate({'clarification': {'questions':[{'id':'date','requirement_ids':['REQ-003'],'question':'What is your preferred launch date?','rationale':'Scheduling','priority':'high','answer_type':'date','resolution_hint':'field'}]},'interpretations': {'questions':[{'requirement_id':'REQ-002','text':'How should attendees pay?', 'options':[{'label':'Online payment'},{'label':'At venue'}], 'resolution_hint':'field'}]},'scenarios':{'questions':[{'requirement_id':'REQ-001','text':'What happens if an event reaches capacity?', 'options':[{'label':'Close registration'},{'label':'Use a waiting list'}]}]}})

@pytest.fixture
def setup(monkeypatch,tmp_path):
    calls=[]
    def req(prompt,schema):
        calls.append(schema.__name__)
        if schema is p1.ExtractionResult:return extraction()
        return p1.CriticResult(verdicts=[p1.CriticVerdict(id='REQ-001',verdict='supported',reason='explicit')])
    def combo(prompt,schema):
        calls.append(schema.__name__)
        return response()
    monkeypatch.setattr(p1,'generate_structured',req)
    monkeypatch.setattr(combined,'generate_structured',combo)
    monkeypatch.setattr(p2,'generate_structured',lambda *a: pytest.fail('Unexpected separate clarification call'))
    monkeypatch.setattr(p3,'generate_structured',lambda *a: pytest.fail('Unexpected separate card call'))
    engines=live_engines()
    svc=ProjectService(ProjectRepository(tmp_path/'project.sqlite'), engines,use_langgraph=False,profile='optimized')
    return svc,calls

def test_three_calls_generate_all_kinds(setup):
    svc,calls=setup
    state=svc.analyze_project(PROMPT)
    assert calls==['ExtractionResult','CriticResult','CombinedResult']
    assert {q.kind for q in state.questions}=={'clarification','interpretation','scenario'}
    assert not state.intelligence_pending
    assert any(q.text=='How should attendees pay?' for q in state.questions)

def test_combined_failure_keeps_project_and_retry_does_not_extract(setup,monkeypatch):
    svc,calls=setup
    with monkeypatch.context() as m:
        def fail(*a):raise LLMError('Quota exhausted')
        m.setattr(combined,'generate_structured',fail)
        client=TestClient(create_app(svc,mode='live'))
        reply=client.post('/projects',json={'prompt':PROMPT})
        assert reply.status_code==201
        saved=ProjectState.model_validate(reply.json())
        assert saved.intelligence_pending and saved.intelligence_warning
        assert saved.requirements and saved.questions # deterministic coverage, not fake LLM results
        assert svc.get_project(saved.project_id)==saved
    recovered=client.post(f'/projects/{saved.project_id}/intelligence/retry')
    assert recovered.status_code==200
    state=ProjectState.model_validate(recovered.json())
    assert not state.intelligence_pending
    assert state.requirements==saved.requirements
    assert {'interpretation','scenario'} <= {q.kind for q in state.questions}
    assert calls==['ExtractionResult','CriticResult','CombinedResult']
    client.post(f'/projects/{saved.project_id}/intelligence/retry')
    assert len(calls)==3

def test_failed_adaptive_preserves_approved_date_and_can_retry(setup,monkeypatch):
    svc,calls=setup
    initial=svc.analyze_project(PROMPT)
    from backend.clarification_engine.models import AdaptiveQuestionSet
    d=Decision(id='D-1',question_id='date',answer='2027-02-15',action='approve',requirement_ids=['REQ-003'])
    client=TestClient(create_app(svc,mode='live'))
    with monkeypatch.context() as m:
        def fail(*a):raise LLMError('Quota exhausted')
        m.setattr(p2,'generate_structured',fail)
        reply=client.post(f'/projects/{initial.project_id}/answers',json=d.model_dump())
        assert reply.status_code==200
        state=ProjectState.model_validate(reply.json())
        assert state.pending_adaptive_ids==['D-1']
        r=next(r for r in state.requirements if r.id=='REQ-003')
        assert r.status=='confirmed' and '2027-02-15' in r.evidence
        assert svc.get_project(initial.project_id)==state
    monkeypatch.setattr(p2,'generate_structured',lambda *a: AdaptiveQuestionSet())
    state=svc.retry_intelligence(initial.project_id)
    assert not state.pending_adaptive_ids and state.intelligence_warning is None
    assert len(state.decisions)==1
    assert calls==['ExtractionResult','CriticResult','CombinedResult']

def test_on_demand_exploration_and_idempotence(setup,monkeypatch):
    svc,calls=setup
    monkeypatch.setattr(combined,'generate_structured',lambda *a:combined.CombinedResult(clarification=p2.QuestionSet(questions=[])))
    initial=svc.analyze_project(PROMPT)
    card_calls=[]
    def fake(*a):
        card_calls.append(1)
        return response().interpretations
    monkeypatch.setattr(p3,'generate_structured',fake)
    client=TestClient(create_app(svc,mode='live'))
    url=f'/projects/{initial.project_id}/explore/REQ-002/interpretation'
    result=client.post(url)
    assert result.status_code==200
    assert any(q['kind']=='interpretation' for q in result.json()['questions'])
    assert client.post(url).status_code==200
    assert len(card_calls)==1
    assert client.post(f'/projects/{initial.project_id}/explore/unknown/interpretation').status_code==422

def test_optimized_langgraph_matches_reference(setup):
    pytest.importorskip('langgraph.graph')
    svc,calls=setup
    graph=Workflow(svc.engines,True,'optimized')
    initial=ProjectState(project_id='test',original_prompt=PROMPT)
    assert graph.run(initial)==svc.workflow.run(initial)
