"""Regression tests for the actual adaptive loop, resolution and editable brief."""
import json
from dataclasses import replace
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.shared.schemas import Decision, Option, Question, ProjectState, Requirement, Resolution, Dependency
from backend.shared.conditions import condition_status, not_applicable_ids
from backend.decision_engine.approvals import process_decision
from backend.decision_engine.semantic_lock import get_semantic_lock
from backend.orchestration.database import ProjectRepository
from backend.orchestration.engine import ProjectService
from backend.orchestration.mock_engines import mock_engines
from backend.orchestration.state import prepare_ranking, merge_questions
from backend.orchestration.live_adapters import rank_all_open_questions, generate_adaptive_clarification_questions
from backend.clarification_engine.models import AdaptiveQuestionSet, ClarificationQuestion

DEMO = ProjectState.model_validate_json((Path(__file__).parent / 'mock_data' / 'adaptive_state.json').read_text())

@pytest.fixture
def svc(tmp_path):
    return ProjectService(ProjectRepository(tmp_path/'adaptive.db'), mock_engines(), False)

def question(state, qid):
    return next(q for q in state.questions if q.id == qid)

def req(state, rid):
    return next(r for r in state.requirements if r.id == rid)

def decision(qid, answer=None, rid=None, action='approve', polarity='include', did=None, detail=None):
    res = None if rid is None else Resolution(requirement_id=rid, mode='detail' if detail else 'full', polarity=None if detail else polarity, details=detail or [])
    return Decision(id=did or 'D-'+qid, question_id=qid, answer=answer, action=action, resolution=res)

@pytest.mark.parametrize('choice,expected', [('pickup','inactive'),('delivery','open'),('both','open')])
def test_actual_conditional_branch_and_full_resolution(svc, choice, expected):
    s = svc.analyze_project(DEMO.original_prompt)
    assert question(s,'Q-RADIUS').status == 'inactive'
    d = decision('Q-DELIVERY',choice,'R-DELIVERY')
    s = svc.submit_answer(s.project_id,d)
    assert question(s,'Q-RADIUS').status == expected
    r = req(s,'R-DELIVERY')
    assert r.status == 'confirmed' and r.original_evidence == 'We might offer home delivery or pickup.'
    assert r.description in get_semantic_lock(s).must_implement
    b = svc.generate_brief(s.project_id)
    assert ('R-RADIUS' in b.not_applicable_requirement_ids) == (choice == 'pickup')
    assert ('Delivery radius' in b.semantic_lock.requires_approval) == (choice != 'pickup')
    if choice == 'pickup':
        with pytest.raises(ValueError):
            svc.submit_answer(s.project_id, decision('Q-RADIUS',5,'R-RADIUS'))
    else:
        s=svc.submit_answer(s.project_id,decision('Q-RADIUS',5,'R-RADIUS'))
        assert req(s,'R-RADIUS').description == 'Delivery radius: 5'


def test_defer_then_answer_later(svc):
    s=svc.analyze_project(DEMO.original_prompt)
    s=svc.submit_answer(s.project_id,decision('Q-DELIVERY',action='defer',did='D0'))
    assert question(s,'Q-DELIVERY').status=='deferred'
    assert question(s,'Q-RADIUS').status=='inactive'
    s=svc.submit_answer(s.project_id,decision('Q-DELIVERY','delivery','R-DELIVERY',did='D1'))
    assert question(s,'Q-RADIUS').status=='open'
    assert [d.action for d in s.decisions]==['defer','approve']


def test_custom_choice_and_invalid_custom():
    s=DEMO.model_copy(deep=True)
    q=question(s,'Q-DELIVERY'); q.allow_other=True
    with pytest.raises(ValueError): process_decision(s,decision(q.id,'random'))
    with pytest.raises(ValueError): process_decision(s,decision(q.id,'other: '))
    out=process_decision(s,decision(q.id,'other: Courier partner','R-DELIVERY'))
    assert req(out,'R-DELIVERY').evidence=='Courier partner'
    assert 'Fulfilment method: Courier partner' in get_semantic_lock(out).must_implement


def test_custom_multi_choice():
    s=DEMO.model_copy(deep=True)
    q=question(s,'Q-DELIVERY'); q.allow_other=True; q.answer_type='multi_choice'
    out=process_decision(s,decision(q.id,['pickup','other: locker'],'R-DELIVERY'))
    assert req(out,'R-DELIVERY').evidence=='Pickup only, locker'
    with pytest.raises(ValueError): process_decision(s,decision(q.id,['other: A','other: B']))


def test_scenario_cannot_authorize_whole_scope():
    s=DEMO.model_copy(deep=True)
    q=question(s,'Q-SCENARIO'); q.requirement_ids=['R-DELIVERY']
    with pytest.raises(ValueError,match='hypothetical'): process_decision(s,decision(q.id,'first','R-DELIVERY'))
    result=process_decision(s,decision(q.id,'first'))
    assert req(result,'R-DELIVERY').status=='unclear'


def test_explicit_resolution_cannot_target_unrelated_requirement():
    with pytest.raises(ValueError): process_decision(DEMO,decision('Q-DELIVERY','pickup','R-DATE'))


def test_detail_does_not_auto_confirm_optional_scope():
    s=DEMO.model_copy(deep=True)
    req(s,'R-DELIVERY').unresolved=['Choice of method','Budget approval']
    result=process_decision(s,decision('Q-DELIVERY','pickup','R-DELIVERY',detail=['Choice of method']))
    assert req(result,'R-DELIVERY').status=='unclear'
    assert req(result,'R-DELIVERY').unresolved==['Budget approval']
    assert not any('Pickup only' in x for x in get_semantic_lock(result).must_implement)


@pytest.mark.parametrize('answer,expected', [('manual','owner responds'),('instant','stock becomes unavailable')])
def test_parallel_reality_selection_changes_followups(svc, answer, expected):
    s=svc.analyze_project(DEMO.original_prompt)
    s=svc.submit_answer(s.project_id,decision('Q-REALITY',answer,'R-ORDER',detail=['Order confirmation method']))
    assert question(s,'Q-REALITY-FOLLOW').status=='open'
    assert expected in question(s,'Q-REALITY-FOLLOW').text
    assert req(s,'R-ORDER').unresolved==[]
    assert any(answer == 'manual' and 'Owner approval' in x or answer == 'instant' and 'Instant confirmation' in x for x in get_semantic_lock(s).must_implement)
    assert not any('Proposed impact' in x for x in get_semantic_lock(s).must_implement)


def test_unknown_bad_cycle_conditions_fail_closed():
    s=DEMO.model_copy(deep=True)
    q=question(s,'Q-RADIUS'); q.depends_on='UNKNOWN'
    assert condition_status(s,q)[0]=='invalid'
    assert question(prepare_ranking(s),q.id).status=='inactive'
    q.depends_on='Q-DELIVERY'; q.show_if='whatever the AI thinks'
    assert condition_status(s,q)[0]=='invalid'
    q.show_if='["delivery"]'; q.answer_type='choice'; q.options=[Option(id='yes',label='Yes')]
    p=question(s,'Q-DELIVERY');p.depends_on=q.id;p.show_if='["yes"]'
    assert condition_status(s,q)[0]=='invalid'


def test_id_collision_remaps_same_batch_parent():
    s=DEMO.model_copy(deep=True)
    new=Question(id='Q-DELIVERY',requirement_ids=['R-DELIVERY'],text='Choose a new delivery provider',answer_type='choice', options=[Option(id='a',label='A'),Option(id='b',label='B')])
    child=Question(id='NEW',requirement_ids=['R-RADIUS'],text='Enter provider radius',answer_type='text',depends_on='Q-DELIVERY',show_if='["a"]')
    merge_questions(s,[new,child])
    new_id=next(q.id for q in s.questions if q.text==new.text)
    assert new_id!='Q-DELIVERY' and question(s,'NEW').depends_on==new_id


def test_ranking_recalculates_distinct_downstream():
    s=DEMO.model_copy(deep=True)
    s.dependencies=[Dependency(prerequisite_id='R-DELIVERY',dependent_id='R-RADIUS',kind='conditional'),Dependency(prerequisite_id='R-RADIUS',dependent_id='R-DELIVERY',kind='conditional')]
    ranked=rank_all_open_questions(prepare_ranking(s))
    assert next(q for q in ranked if q.id=='Q-DELIVERY').priority==50


def test_adaptive_live_adapter_receives_interpretation_and_scenario_history(monkeypatch):
    s=process_decision(DEMO,decision('Q-REALITY','manual'))
    s=process_decision(s,decision('Q-SCENARIO','first'))
    from backend.clarification_engine import engine
    seen={}
    def fake(prompt,schema):
        seen.update(json.loads(prompt.split('INPUT JSON:\n')[-1]))
        return AdaptiveQuestionSet(questions=[ClarificationQuestion(id='FOLLOW',requirement_ids=['R-ORDER'],question='How long should approval take?',rationale='Depends on the chosen workflow',priority='high',answer_type='short_text')])
    monkeypatch.setattr(engine,'generate_structured',fake)
    qs,_=generate_adaptive_clarification_questions(s,s.decisions[-1])
    assert [x['question_id'] for x in seen['answers']]==['Q-REALITY','Q-SCENARIO']
    assert qs[0].id=='FOLLOW'


def test_core_profile_skips_advanced_calls(tmp_path):
    def forbidden(s): pytest.fail('advanced stage should not run in core mode')
    engines=replace(mock_engines(),interpretations=forbidden,scenarios=forbidden)
    service=ProjectService(ProjectRepository(tmp_path/'core.db'),engines,False,profile='core')
    s=service.analyze_project(DEMO.original_prompt)
    assert all(q.kind=='clarification' for q in s.questions)
    s=service.submit_answer(s.project_id,decision('Q-DELIVERY','delivery','R-DELIVERY'))
    assert question(s,'Q-RADIUS').status=='open'


def test_edit_persists_without_approving_scope_and_staleness(svc):
    client=TestClient(create_app(svc,mode='mock'))
    assert client.get('/').status_code==200 and client.get('/assets/app.js').status_code==200
    s=svc.analyze_project(DEMO.original_prompt); pid=s.project_id
    base=f'/projects/{pid}/brief'; b=client.get(base).json()
    edit='Custom draft — not approved scope.'
    saved=client.put(base+'/edit',json={'markdown':edit,'revision':b['draft_revision']})
    assert saved.status_code==200 and saved.json()['edited_markdown']==edit
    assert svc.get_project(pid).requirements==s.requirements
    assert client.get(base+'/markdown').text==edit
    assert client.put(base+'/edit',json={'markdown':'stale','revision':b['draft_revision']}).status_code==409
    svc.submit_answer(pid,decision('Q-DELIVERY','pickup','R-DELIVERY'))
    updated=client.get(base).json()
    assert updated['edited_markdown_stale'] and updated['edited_markdown']==edit
    assert client.get(base+'/markdown').text==updated['markdown']


def test_actual_graph_advanced_and_core_branches(tmp_path):
    pytest.importorskip('langgraph.graph')
    for profile in ('core','advanced'):
        actual=ProjectService(ProjectRepository(tmp_path/f'{profile}-g.db'),mock_engines(),True,profile=profile)
        direct=ProjectService(ProjectRepository(tmp_path/f'{profile}-d.db'),mock_engines(),False,profile=profile)
        a,b=actual.analyze_project(DEMO.original_prompt),direct.analyze_project(DEMO.original_prompt)
        assert a.model_dump(exclude={'project_id'})==b.model_dump(exclude={'project_id'})
        d=decision('Q-DELIVERY','delivery','R-DELIVERY')
        a,b=actual.submit_answer(a.project_id,d),direct.submit_answer(b.project_id,d)
        assert a.model_dump(exclude={'project_id'})==b.model_dump(exclude={'project_id'})


def test_custom_parent_is_not_assumed_to_exclude_conditional_field():
    s=DEMO.model_copy(deep=True)
    question(s,'Q-DELIVERY').allow_other=True
    s=process_decision(s,decision('Q-DELIVERY','other: Third-party courier','R-DELIVERY'))
    assert condition_status(s,question(s,'Q-RADIUS'))[0]=='waiting'
    assert 'R-RADIUS' not in not_applicable_ids(s)
