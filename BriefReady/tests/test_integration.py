"""Offline integration tests; graph-specific tests require installed LangGraph."""
from dataclasses import replace
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.shared.schemas import Decision, Dependency, Question, Requirement, SemanticLock
from backend.orchestration.database import ProjectRepository, StateConflict
from backend.orchestration.engine import ProjectService
from backend.orchestration.mock_engines import mock_engines, bakery_fixture
from backend.orchestration.brief_generator import build_brief
from backend.orchestration.state import merge_questions

PROMPT = bakery_fixture().original_prompt
PAY = Decision(id='DEC-001', question_id='Q-001', answer='store', action='approve', requirement_ids=['REQ-002'])


@pytest.fixture
def svc(tmp_path):
    return ProjectService(ProjectRepository(tmp_path / 'test.sqlite3'), mock_engines(), use_langgraph=False)


@pytest.fixture
def client(svc):
    return TestClient(create_app(svc, mode='mock'))


def test_create_and_reload(svc):
    state = svc.analyze_project(PROMPT)
    assert len(state.requirements) == 4
    assert {q.kind for q in state.questions} == {'clarification', 'interpretation', 'scenario'}
    assert state.questions[0].id == 'Q-001'
    reopened = ProjectService(ProjectRepository(svc.repository.path), mock_engines(), False)
    assert reopened.get_project(state.project_id) == state


def test_apply_answer_and_preserve_history(svc):
    state = svc.analyze_project(PROMPT)
    result = svc.submit_answer(state.project_id, PAY)
    assert next(r for r in result.requirements if r.id == 'REQ-002').polarity == 'exclude'
    assert next(q for q in result.questions if q.id == 'Q-001').status == 'answered'
    assert len(result.questions) == len(state.questions)
    assert result.decisions == [PAY]
    assert svc.get_project(state.project_id) == result


def test_no_reextract_on_answer(tmp_path):
    calls = []
    base = mock_engines()
    def analyze(prompt):
        calls.append(prompt)
        return base.analyze(prompt)
    service = ProjectService(ProjectRepository(tmp_path / 'a.db'), replace(base, analyze=analyze), False)
    state = service.analyze_project(PROMPT)
    service.submit_answer(state.project_id, PAY)
    assert calls == [PROMPT]


def test_defer_skips_generation(tmp_path):
    base = mock_engines()
    calls = []
    def scenarios(state):
        calls.append(state.project_id)
        return base.scenarios(state)
    service = ProjectService(ProjectRepository(tmp_path / 'a.db'), replace(base, scenarios=scenarios), False)
    state = service.analyze_project(PROMPT)
    result = service.submit_answer(state.project_id, Decision(id='D2', question_id='Q-002', action='defer'))
    assert next(q for q in result.questions if q.id == 'Q-002').status == 'deferred'
    assert calls == [state.project_id]
    assert 'What is the launch deadline?' in service.generate_brief(state.project_id).semantic_lock.requires_approval


def test_retry_idempotent(svc):
    state = svc.analyze_project(PROMPT)
    result = svc.submit_answer(state.project_id, PAY)
    version = svc.repository.load(state.project_id)[1]
    assert svc.submit_answer(state.project_id, PAY) == result
    assert svc.repository.load(state.project_id)[1] == version


def test_invalid_decision_atomic(svc):
    state = svc.analyze_project(PROMPT)
    with pytest.raises(ValueError):
        svc.submit_answer(state.project_id, PAY.model_copy(update={'answer':'invented'}))
    assert svc.get_project(state.project_id) == state


def test_refresh_failure_atomic(tmp_path):
    base = mock_engines()
    def scenarios(state):
        if state.decisions:
            raise RuntimeError('temporary failure')
        return base.scenarios(state)
    service = ProjectService(ProjectRepository(tmp_path / 'a.db'), replace(base, scenarios=scenarios), False)
    state = service.analyze_project(PROMPT)
    with pytest.raises(RuntimeError):
        service.submit_answer(state.project_id, PAY)
    assert service.get_project(state.project_id) == state


def test_optimistic_version(svc):
    state = svc.analyze_project(PROMPT)
    a, v = svc.repository.load(state.project_id)
    svc.repository.save(a, v)
    with pytest.raises(StateConflict):
        svc.repository.save(a, v)


def test_unknown_project(client):
    assert client.get('/projects/missing').status_code == 404


def test_api_flow(client):
    assert client.get('/health').json() == {'status':'ok','mode':'mock'}
    created = client.post('/projects', json={'prompt':PROMPT})
    assert created.status_code == 201
    pid = created.json()['project_id']
    assert client.get(f'/projects/{pid}').json() == created.json()
    answer = client.post(f'/projects/{pid}/answers', json=PAY.model_dump())
    assert answer.status_code == 200
    b = client.get(f'/projects/{pid}/brief')
    assert b.status_code == 200
    assert 'Online payments' in b.json()['semantic_lock']['must_not_implement']
    assert not any(d['description']=='Online payments' for d in b.json()['deliverables'])
    md = client.get(f'/projects/{pid}/brief/markdown')
    assert md.status_code == 200 and md.text == b.json()['markdown']
    assert 'attachment' in md.headers['content-disposition']


def test_bad_input(client):
    assert client.post('/projects', json={'prompt':' '}).status_code == 422
    assert client.post('/projects', json={'prompt':'Some other project'}).status_code == 422
    assert client.post('/projects', json={}).status_code == 422


def test_api_bad_answer(client):
    pid = client.post('/projects',json={'prompt':PROMPT}).json()['project_id']
    assert client.post(f'/projects/{pid}/answers',json=PAY.model_copy(update={'answer':'bad'}).model_dump()).status_code == 422


def test_inactive_question_reactivation(tmp_path):
    base = mock_engines()
    def rank(state):
        return [q for q in base.rank(state) if q.id != 'Q-002' or state.decisions]
    service = ProjectService(ProjectRepository(tmp_path / 'a.db'), replace(base, rank=rank), False)
    state = service.analyze_project(PROMPT)
    assert next(q for q in state.questions if q.id=='Q-002').status == 'inactive'
    result = service.submit_answer(state.project_id, PAY)
    assert next(q for q in result.questions if q.id=='Q-002').status == 'open'


def test_merge_ignores_duplicates_and_unknown_targets():
    state = bakery_fixture()
    q = state.questions[0]
    merge_questions(state, [q.model_copy(update={'id':'other'}), q.model_copy(update={'id':'X','requirement_ids':['fake']})])
    assert len(state.questions) == 3


def test_brief_blocked_and_excluded(svc):
    state = svc.analyze_project(PROMPT)
    brief = svc.generate_brief(state.project_id)
    assert all(d.status=='blocked' for d in brief.deliverables)
    assert 'Mandatory customer account creation' in brief.semantic_lock.must_not_implement
    assert not any('Implement and verify' in p for p in brief.implementation_plan)
    assert 'Maybe add online payments.' in brief.markdown


def test_hard_dependency_and_order():
    state = bakery_fixture()
    state.questions = []
    state.requirements = [Requirement(id='A', description='A', status='confirmed',source='client_prompt',polarity='include'),
                          Requirement(id='B', description='B', status='confirmed',source='client_prompt',polarity='include')]
    state.dependencies = [Dependency(prerequisite_id='B',dependent_id='A',kind='hard')]
    lock = SemanticLock(must_implement=['A','B'])
    b = build_brief(state, lock)
    assert [x for x in b.implementation_plan if x.startswith('Implement')] == ['Implement and verify B: B','Implement and verify A: A']
    state.requirements[1].unresolved=['Needs approval']
    assert all(d.status=='blocked' for d in build_brief(state,lock).deliverables)
    state.requirements[1].unresolved=[]
    state.dependencies.append(Dependency(prerequisite_id='A',dependent_id='B',kind='hard'))
    assert all(d.status=='blocked' for d in build_brief(state,lock).deliverables)


def test_llm_error_status(tmp_path):
    from backend.shared.llm_client import LLMError
    base = mock_engines()
    def fail(prompt):
        raise LLMError('Gemini temporarily unavailable.')
    service = ProjectService(ProjectRepository(tmp_path/'a.db'), replace(base, analyze=fail), False)
    client = TestClient(create_app(service,mode='mock'))
    r = client.post('/projects',json={'prompt':PROMPT})
    assert r.status_code == 503
    assert r.json()['detail'] == 'Gemini temporarily unavailable.'


def test_actual_langgraph_matches_reference(tmp_path):
    pytest.importorskip('langgraph.graph')
    graph = ProjectService(ProjectRepository(tmp_path/'actual.db'), mock_engines(), True)
    ref = ProjectService(ProjectRepository(tmp_path/'ref.db'), mock_engines(), False)
    a, b = graph.analyze_project(PROMPT), ref.analyze_project(PROMPT)
    assert a.model_dump(exclude={'project_id'}) == b.model_dump(exclude={'project_id'})
    a, b = graph.submit_answer(a.project_id,PAY), ref.submit_answer(b.project_id,PAY)
    assert a.model_dump(exclude={'project_id'}) == b.model_dump(exclude={'project_id'})
    d = Decision(id='D2',question_id='Q-002',action='defer')
    a,b = graph.submit_answer(a.project_id,d),ref.submit_answer(b.project_id,d)
    assert a.model_dump(exclude={'project_id'}) == b.model_dump(exclude={'project_id'})


def test_project_prompt_length_limit(client):
    response = client.post('/projects', json={'prompt': 'x' * 30001})
    assert response.status_code == 422
