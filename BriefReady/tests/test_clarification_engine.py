import pytest
from backend.clarification_engine import engine
from backend.clarification_engine.models import *


def req(id, status='unclear'):
    return RequirementInput(id=id, description=f'Requirement {id}', status=status,
                            unresolved=['Needs clarification'])


def q(id, reqids, priority='high', answer_type='single_choice'):
    opts = [QuestionOption(label='Yes', value='yes'), QuestionOption(label='No', value='no')] if answer_type == 'single_choice' else []
    return ClarificationQuestion(id=id, requirement_ids=reqids, question='What do you prefer?',
        rationale='Affects scope', priority=priority, answer_type=answer_type, options=opts)


def test_no_questions_when_all_confirmed(monkeypatch):
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: pytest.fail('LLM should not be called'))
    result = engine.generate_questions('Build a site', [req('R1','confirmed')])
    assert result.questions == []


def test_empty_prompt_rejected():
    with pytest.raises(ValueError):
        engine.generate_questions(' ', [req('R1')])


def test_initial_filters_bad_refs_and_sorts_caps(monkeypatch):
    questions = [q(f'Q{i}', ['R1'], 'low') for i in range(9)] + [q('BAD',['NOPE'])]
    questions += [q('HIGH',['R1'],'high')]
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: QuestionSet(questions=questions))
    result = engine.generate_questions('Build site', [req('R1')])
    assert len(result.questions) == 8
    assert result.questions[0].priority == 'high'
    assert all(set(x.requirement_ids) <= {'R1'} for x in result.questions)
    assert result.coverage_notes


def test_rejects_choice_without_options(monkeypatch):
    bad = ClarificationQuestion(id='Q1', requirement_ids=['R1'], question='Choose?', rationale='x', priority='high', answer_type='single_choice')
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: QuestionSet(questions=[bad]))
    assert engine.generate_questions('Build site', [req('R1')]).questions == []


def test_groups_requirements_in_one_question(monkeypatch):
    grouped = q('Q1',['R1','R2'])
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: QuestionSet(questions=[grouped]))
    result = engine.generate_questions('Build site', [req('R1'), req('R2')])
    assert result.questions[0].requirement_ids == ['R1','R2']


def test_adaptive_rejects_unknown_question_and_does_not_call_llm(monkeypatch):
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: pytest.fail('LLM should not be called'))
    with pytest.raises(ValueError):
        engine.generate_adaptive_questions('Build site', [req('R1')], [], [Answer(question_id='bad', value='yes')])


def test_adaptive_filters_confirmed_and_answered(monkeypatch):
    prev = q('Q1',['R1'])
    follow = q('Q2',['R1'])
    invalid = q('Q3',['R2'])
    response = AdaptiveQuestionSet(questions=[follow, invalid], resolved_requirement_ids=['R1','R2'], still_unclear_requirement_ids=['R1'])
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: response)
    result = engine.generate_adaptive_questions('Build site', [req('R1'), req('R2','confirmed')], [prev], [Answer(question_id='Q1', value='yes')])
    assert [x.id for x in result.questions] == ['Q2']
    assert result.resolved_requirement_ids == ['R1']


def test_adaptive_empty_answers_is_noop(monkeypatch):
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: pytest.fail('LLM should not be called'))
    result = engine.generate_adaptive_questions('Build site', [req('R1')], [], [])
    assert not result.questions


def test_adaptive_does_not_upgrade_requirement(monkeypatch):
    r = req('R1')
    prev = q('Q1',['R1'])
    monkeypatch.setattr(engine, 'generate_structured', lambda *a: AdaptiveQuestionSet(resolved_requirement_ids=['R1']))
    engine.generate_adaptive_questions('Build site', [r], [prev], [Answer(question_id='Q1', value='yes')])
    assert r.status == 'unclear'
