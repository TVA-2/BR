"""Regressions for the reported deferred/launch-date registry bug."""
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.shared.schemas import Decision, Option, ProjectState, Question, Requirement, Resolution
from backend.decision_engine.approvals import process_decision
from backend.decision_engine.semantic_lock import get_semantic_lock
from backend.orchestration.database import ProjectRepository
from backend.orchestration.engine import ProjectService
from backend.orchestration.mock_engines import mock_engines
from backend.main import create_app

DEMO = ProjectState.model_validate_json((Path(__file__).parent / 'mock_data' / 'adaptive_state.json').read_text())


def item(state, rid):
    return next(r for r in state.requirements if r.id == rid)


def question(state, qid):
    return next(q for q in state.questions if q.id == qid)


def answer(qid, value=None, id='D1', **kw):
    return Decision(id=id, question_id=qid, answer=value, action=kw.pop('action', 'approve'), **kw)


@pytest.mark.parametrize('wording', [
    'What is your preferred launch date?', 'When should the website launch?',
    'What is the target deadline?', 'When is the planned go-live date?',
])
def test_paraphrased_date_updates_original_registry(wording):
    state = DEMO.model_copy(deep=True)
    q = question(state, 'Q-DATE')
    q.text = wording
    q.resolution_hint = 'rule'  # even if a model omits the field hint
    state = process_decision(state, answer(q.id, '2027-02-15'))
    r = item(state, 'R-DATE')
    assert r.status == 'confirmed' and r.source == 'client_decision'
    assert r.evidence == '2027-02-15' and r.decision_id == 'D1'
    assert r.original_evidence == 'The launch date is not decided.'
    assert r.description == 'Launch date: 2027-02-15'
    assert len(state.requirements) == len(DEMO.requirements)
    assert r.description in get_semantic_lock(state).must_implement
    assert 'Launch date' not in get_semantic_lock(state).requires_approval


@pytest.mark.parametrize('qid,rid,value,expected', [
    ('Q-DATE','R-DATE','2027-03-01','2027-03-01'),
    ('Q-DELIVERY','R-DELIVERY','pickup','Pickup only'),
])
def test_defer_and_answer_without_special_resolution_through_api(tmp_path, qid, rid, value, expected):
    db = tmp_path / 'registry.db'
    svc = ProjectService(ProjectRepository(db), mock_engines(), False)
    client = TestClient(create_app(svc, mode='mock'))
    pid = client.post('/projects', json={'prompt': DEMO.original_prompt}).json()['project_id']
    url = f'/projects/{pid}/answers'
    d = client.post(url, json=answer(qid, id='D0', action='defer').model_dump())
    assert d.status_code == 200
    assert item(ProjectState.model_validate(d.json()), rid).status == 'unclear'
    d = client.post(url, json=answer(qid, value).model_dump())
    assert d.status_code == 200, d.text
    new = ProjectState.model_validate(d.json())
    r = item(new, rid)
    assert r.status == 'confirmed' and r.evidence == expected
    assert r.source == 'client_decision' and r.decision_id == 'D1'
    assert question(new, qid).status == 'answered'
    assert [d.action for d in new.decisions] == ['defer','approve']
    assert r == item(ProjectService(ProjectRepository(db), mock_engines(), False).get_project(pid), rid)
    brief = client.get(f'/projects/{pid}/brief').json()
    assert r.description in brief['semantic_lock']['must_implement']
    assert any(x['id']==rid and x['status']=='confirmed' for x in brief['requirements'])
    assert expected in brief['markdown']
    if qid == 'Q-DELIVERY':
        assert question(new, 'Q-RADIUS').status == 'inactive'


def test_date_resolves_only_date_details():
    s = DEMO.model_copy(deep=True)
    item(s, 'R-DATE').unresolved = ['Exact launch date not specified', 'Launch approval process', 'Project budget']
    s = process_decision(s, answer('Q-DATE', '2027-01-15'))
    r = item(s, 'R-DATE')
    assert r.status == 'confirmed'
    assert r.unresolved == ['Launch approval process', 'Project budget']
    lock = get_semantic_lock(s)
    assert r.description in lock.must_implement
    assert any('Launch approval process' in x for x in lock.requires_approval)


def test_missing_date_can_be_confirmed():
    s = DEMO.model_copy(deep=True)
    r = item(s, 'R-DATE')
    r.status = 'missing'; r.source = 'ai_suggestion'; r.evidence = None
    s = process_decision(s, answer('Q-DATE','2027-01-15'))
    assert item(s, 'R-DATE').status == 'confirmed'
    assert item(s, 'R-DATE').original_evidence is None


def test_date_subdetail_cannot_approve_unrelated_optional_scope():
    s = DEMO.model_copy(deep=True)
    q = question(s, 'Q-DATE'); q.requirement_ids = ['R-DELIVERY']
    q.text = 'What date should delivery service start?'
    s = process_decision(s, answer(q.id, '2027-01-15'))
    assert item(s,'R-DELIVERY').status == 'unclear'
    assert 'Fulfilment method' in get_semantic_lock(s).requires_approval


def test_record_only_and_explicit_review_of_old_answer(tmp_path):
    svc = ProjectService(ProjectRepository(tmp_path/'review.db'), mock_engines(), False)
    s = svc.analyze_project(DEMO.original_prompt)
    pid = s.project_id
    first = answer('Q-DATE','2027-02-15',record_only=True)
    s = svc.submit_answer(pid,first)
    assert item(s,'R-DATE').status == 'unclear'
    assert question(s,'Q-DATE').status == 'answered'
    assert len(s.requirements) == len(DEMO.requirements)+1
    full = Resolution(requirement_id='R-DATE',mode='full',polarity='include')
    with pytest.raises(ValueError):
        svc.submit_answer(pid,answer('Q-DATE','2027-02-16',id='D2',resolution=full))
    second = answer('Q-DATE','2027-02-15',id='D2',resolution=full)
    s = svc.submit_answer(pid,second)
    r = item(s,'R-DATE')
    assert r.status == 'confirmed' and r.evidence == '2027-02-15' and r.decision_id == 'D2'
    assert len(s.requirements) == len(DEMO.requirements)
    assert [d.id for d in s.decisions] == ['D1','D2']
    assert svc.submit_answer(pid,second) == s  # retries remain idempotent
    assert r.description in svc.generate_brief(pid).semantic_lock.must_implement


def test_generic_scope_boolean_does_not_require_special_dropdown():
    s = DEMO.model_copy(deep=True)
    r = item(s,'R-DELIVERY'); r.description='Home delivery'
    q = question(s,'Q-DELIVERY'); q.text='Do you want Home delivery?'; q.answer_type='boolean'; q.options=[]
    s = process_decision(s,answer(q.id,False))
    assert item(s,r.id).status=='confirmed' and item(s,r.id).polarity=='exclude'
    assert 'Home delivery' in get_semantic_lock(s).must_not_implement


def test_no_auto_confirmation_for_uncertain_or_negative_choice():
    s=DEMO.model_copy(deep=True); q=question(s,'Q-DELIVERY')
    q.options.extend([Option(id='tbd',label='Not sure yet'),Option(id='none',label='No delivery')])
    with pytest.raises(ValueError,match='undecided'):
        process_decision(s,answer(q.id,'tbd'))
    s=process_decision(s,answer(q.id,'none'))
    assert item(s,'R-DELIVERY').status=='unclear'


def test_hint_does_not_discard_unrelated_unresolved_details():
    s=DEMO.model_copy(deep=True); item(s,'R-DELIVERY').unresolved=['Pricing model','Eligibility']
    s=process_decision(s,answer('Q-DELIVERY','pickup'))
    assert item(s,'R-DELIVERY').status=='unclear'
    assert item(s,'R-DELIVERY').unresolved==['Pricing model','Eligibility']


def test_field_with_extracted_uncertainty_and_unrelated_detail():
    s=DEMO.model_copy(deep=True)
    item(s,'R-DELIVERY').unresolved=['Delivery method not specified','Pricing model']
    s=process_decision(s,answer('Q-DELIVERY','pickup'))
    r=item(s,'R-DELIVERY')
    assert r.status=='confirmed' and r.evidence=='Pickup only'
    assert r.unresolved==['Pricing model']
    assert r.description in get_semantic_lock(s).must_implement


def test_mislabelled_field_hint_does_not_approve_optional_feature():
    s=DEMO.model_copy(deep=True)
    item(s,'R-DELIVERY').description='Online payments'
    q=question(s,'Q-DELIVERY'); q.text='Which provider should process payments?'
    q.options=[Option(id='a',label='Provider A'),Option(id='b',label='Provider B')]
    s=process_decision(s,answer(q.id,'a'))
    assert item(s,'R-DELIVERY').status=='unclear'
