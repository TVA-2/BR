import json
from pathlib import Path
from unittest.mock import patch

import pytest
from backend.shared.schemas import Decision, Option, ProjectState, Question, Requirement
from backend.decision_engine.engine import (
    generate_interpretations, generate_scenarios, process_decision, get_semantic_lock,
)
from backend.decision_engine.ambiguity import DraftResult

DATA = Path(__file__).parent / 'mock_data'


@pytest.fixture
def state():
    return ProjectState.model_validate_json((DATA / 'bakery_state.json').read_text(encoding='utf-8'))


def answer(qid, value=None, action='approve', id='DEC-X', reqs=None):
    return Decision(id=id, question_id=qid, answer=value, action=action, requirement_ids=reqs or [])


def draft(rid, text, labels, implications=None):
    return {'requirement_id': rid, 'text': text, 'options': [{'label': label, 'implications': implications or []} for label in labels]}


def fake_cards(*items):
    return patch('backend.decision_engine.ambiguity.generate_structured', return_value=DraftResult.model_validate({'questions': list(items)}))


def test_interpretations_filtered_and_stable(state):
    state.questions = [q for q in state.questions if q.kind != 'interpretation']
    with fake_cards(draft('REQ-001','Confirm automatically or manually?', ['Instant confirmation','Owner approval']),
                    draft('REQ-004','Force login?', ['Yes','No']),
                    draft('BAD','Invent a feature?', ['A','B'])):
        first = generate_interpretations(state)
        second = generate_interpretations(state)
    assert first == second and len(first) == 1
    assert first[0].kind == 'interpretation' and first[0].options[-1].id == 'defer'
    assert state.questions[-1].id == 'Q-002'


def test_existing_interpretation_not_duplicated(state):
    with fake_cards(draft('REQ-001','Another wording?', ['A','B'])):
        assert generate_interpretations(state) == []


def test_scenario_and_implications_are_not_confirmed(state):
    with fake_cards(draft('REQ-001','Two buyers want the last cake. What happens?', ['First accepted order wins','Owner decides'], ['Invented technical suggestion'])):
        cards = generate_scenarios(state)
    assert len(cards) == 1 and cards[0].kind == 'scenario'
    assert len(state.requirements) == 4
    state.questions.extend(cards)
    updated = process_decision(state, answer(cards[0].id, cards[0].options[0].id))
    lock = get_semantic_lock(updated)
    assert any('First accepted order wins' in x for x in lock.must_implement)
    assert all('Invented technical suggestion' not in x for x in lock.must_implement)


def test_invalid_options_and_duplicate_text(state):
    with fake_cards(draft('REQ-001','What happens?', ['Same',' same ','Not decided yet']),
                    draft('REQ-002','How should customers pay?', ['A','B'])):
        assert generate_scenarios(state) == []


def test_no_eligible_targets_skips_llm(state):
    state.requirements = [r for r in state.requirements if r.polarity == 'exclude']
    with fake_cards() as llm:
        assert generate_interpretations(state) == []
        assert generate_scenarios(state) == []
        llm.assert_not_called()


def test_payment_fixture_and_lock(state):
    d = Decision.model_validate_json((DATA / 'bakery_decision.json').read_text(encoding='utf-8'))
    updated = process_decision(state, d)
    r = next(r for r in updated.requirements if r.id == 'REQ-002')
    assert (r.status, r.polarity, r.source, r.evidence) == ('confirmed','exclude','client_decision','Payment at store only')
    assert r.decision_id == d.id
    assert state.requirements[1].status == 'unclear'
    assert updated.original_prompt == state.original_prompt
    lock = get_semantic_lock(updated)
    assert 'Online payments' in lock.must_not_implement
    assert 'Mandatory customer account creation' in lock.must_not_implement
    assert 'Online cake ordering' in lock.must_implement
    assert 'Online payments' not in lock.must_implement


def test_approve_online_payment(state):
    updated = process_decision(state, answer('Q-001','online'))
    assert 'Online payments' in get_semantic_lock(updated).must_implement


def test_approve_manual_order_confirmation(state):
    updated = process_decision(state, answer('Q-003','manual'))
    assert updated.requirements[0].unresolved == []
    assert updated.requirements[0].source == 'client_prompt'
    assert 'How should orders be confirmed? — Owner approval' in get_semantic_lock(updated).must_implement


def test_date_resolution(state):
    updated = process_decision(state, answer('Q-002','2027-01-15'))
    assert updated.requirements[2].description == 'Launch deadline: 2027-01-15'
    assert 'Launch deadline: 2027-01-15' in get_semantic_lock(updated).must_implement


@pytest.mark.parametrize('value', ['2027-02-30','15 January',True,None])
def test_invalid_date(state,value):
    with pytest.raises(ValueError):
        process_decision(state, answer('Q-002',value))


def test_defer_keeps_uncertainty(state):
    updated = process_decision(state, answer('Q-001','defer'))
    assert updated.questions[0].status == 'deferred'
    assert updated.decisions[0].action == 'defer' and updated.decisions[0].answer is None
    assert updated.requirements[1].status == 'unclear'
    assert 'Online payments' in get_semantic_lock(updated).requires_approval


def test_reject_interpretation_not_scope_exclusion(state):
    updated = process_decision(state, answer('Q-003',action='reject'))
    assert 'Online cake ordering' in get_semantic_lock(updated).must_implement
    assert updated.requirements[0].unresolved


def test_explicit_scope_rejection(state):
    state.questions.append(Question(id='Q-DIRECT',requirement_ids=['REQ-002'],text='Should we include Online payments?',answer_type='boolean'))
    updated = process_decision(state, answer('Q-DIRECT',action='reject'))
    assert 'Online payments' in get_semantic_lock(updated).must_not_implement


@pytest.mark.parametrize('d', [answer('UNKNOWN','online'),answer('Q-001','made-up'),answer('Q-001','online',reqs=['REQ-004']),answer('Q-001','online',action='defer')])
def test_bad_decisions_rejected(state,d):
    with pytest.raises(ValueError):
        process_decision(state,d)
    assert state.requirements[1].status == 'unclear'


def test_retry_idempotent_and_reused_id_conflicts(state):
    d = answer('Q-001','store')
    updated = process_decision(state,d)
    assert process_decision(updated,d) == updated
    with pytest.raises(ValueError):
        process_decision(updated,answer('Q-001','online'))
    with pytest.raises(ValueError):
        process_decision(updated,answer('Q-001','online',id='NEW'))


def test_conflicting_scope_across_questions(state):
    state.questions.append(Question(id='Q-DIRECT',requirement_ids=['REQ-004'],text='Should we include Mandatory customer account creation?',answer_type='boolean'))
    with pytest.raises(ValueError,match='conflicts'):
        process_decision(state, answer('Q-DIRECT',True))


def test_semantic_lock_rejects_unproven_confirmations(state):
    state.requirements += [Requirement(id='BAD1',description='Stripe',status='confirmed',source='ai_suggestion',polarity='include'),
                           Requirement(id='BAD2',description='Hosting',status='confirmed',source='client_prompt',evidence='Made up quote',polarity='include'),
                           Requirement(id='BAD3',description='Fake approved decision',status='confirmed',source='client_decision',decision_id='NOPE',polarity='include')]
    lock = get_semantic_lock(state)
    for label in ['Stripe','Hosting','Fake approved decision']:
        assert label in lock.requires_approval and label not in lock.must_implement


def test_conflicting_duplicate_description_is_blocked(state):
    state.requirements.append(Requirement(id='DUP',description='Online cake ordering',status='confirmed',source='client_prompt',evidence=state.requirements[0].evidence,polarity='exclude'))
    lock = get_semantic_lock(state)
    assert 'Online cake ordering' in lock.requires_approval
    assert 'Online cake ordering' not in lock.must_implement
    assert 'Online cake ordering' not in lock.must_not_implement


def test_general_scenario_does_not_confirm_optional_feature(state):
    state.questions.append(Question(id='Q-S',requirement_ids=['REQ-002'],text='If a payment fails, what should happen?',kind='scenario',answer_type='choice',options=[Option(id='retry',label='Let the customer retry')]))
    updated = process_decision(state,answer('Q-S','retry'))
    assert updated.requirements[1].status == 'unclear'
    assert 'Online payments' not in get_semantic_lock(updated).must_implement
    assert not any('Let the customer retry' in x for x in get_semantic_lock(updated).must_implement)
    assert any('Let the customer retry' in x for x in get_semantic_lock(updated).requires_approval)


def test_llm_failure_propagates(state):
    with patch('backend.decision_engine.ambiguity.generate_structured',side_effect=RuntimeError('unavailable')):
        with pytest.raises(RuntimeError,match='unavailable'):
            generate_scenarios(state)
