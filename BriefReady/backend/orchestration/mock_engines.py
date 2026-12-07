"""Explicit bakery demo: fixture-backed generation, real Person 3 decision logic."""
from pathlib import Path
from backend.shared.schemas import ProjectState, Question, Option
from .graph import Engines
from .live_adapters import map_explicit_question_dependencies, rank_all_open_questions

FIXTURE = Path(__file__).resolve().parents[2] / 'tests' / 'mock_data' / 'bakery_state.json'


def bakery_fixture() -> ProjectState:
    return ProjectState.model_validate_json(FIXTURE.read_text(encoding='utf-8'))


def mock_engines() -> Engines:
    from backend.decision_engine.engine import process_decision, get_semantic_lock
    fixture = bakery_fixture()
    adaptive_fixture = ProjectState.model_validate_json((FIXTURE.parent / 'adaptive_state.json').read_text(encoding='utf-8'))

    def fixture_for(prompt):
        for f in (fixture, adaptive_fixture):
            if prompt.strip() == f.original_prompt.strip():
                return f
        raise ValueError('Mock mode accepts only the two bakery demo prompts; use live mode for other requests.')

    def analyze(prompt):
        return [r.model_copy(deep=True) for r in fixture_for(prompt).requirements]

    def questions(state):
        return [q.model_copy(deep=True) for q in fixture_for(state.original_prompt).questions if q.kind == 'clarification']

    def interpretations(state):
        return [q.model_copy(deep=True) for q in fixture_for(state.original_prompt).questions if q.kind == 'interpretation']

    def scenarios(state):
        if fixture_for(state.original_prompt) is adaptive_fixture:
            return [q.model_copy(deep=True) for q in adaptive_fixture.questions if q.kind == 'scenario']
        return [Question(id='SCN-MOCK-001', requirement_ids=['REQ-001'], kind='scenario',
                         answer_type='choice', text='What happens if two customers order the last available cake?',
                         options=[Option(id='first', label='First accepted order wins'),
                                  Option(id='manual', label='Owner decides'),
                                  Option(id='defer', label='Not decided yet')], impact=4, risk=3)]

    def rank(state):
        if fixture_for(state.original_prompt) is adaptive_fixture:
            return rank_all_open_questions(state)
        ranked = [q.model_copy(deep=True) for q in state.questions if q.status == 'open']
        for q in ranked:
            q.priority = q.impact * q.risk / q.effort
        return sorted(ranked, key=lambda q: (-q.priority, q.id))

    def adaptive(state, decision):
        if fixture_for(state.original_prompt) is not adaptive_fixture or decision.action != 'approve':
            return []
        if decision.question_id == 'Q-REALITY' and decision.answer in ('instant', 'manual'):
            text = ('How long may an order remain pending before the owner responds?' if decision.answer == 'manual'
                    else 'What should happen if stock becomes unavailable during checkout?')
            return [Question(id='Q-REALITY-FOLLOW', requirement_ids=['R-ORDER'], text=text,
                             answer_type='text', resolution_hint='detail', depends_on='Q-REALITY',
                             show_if=f'["{decision.answer}"]', why='Follow-up caused by the selected interpretation.', impact=4, risk=3)]
        return []

    return Engines(analyze, map_explicit_question_dependencies, questions, rank, interpretations, scenarios,
                   process_decision, get_semantic_lock, adaptive_questions=adaptive)
