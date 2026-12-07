"""Small, non-executable condition language: JSON array of parent answer IDs.
A single exact ID is accepted for legacy data. Never eval natural language.
"""
import json
from .schemas import ProjectState, Question


def allowed_answers(q: Question) -> set[str]:
    if q.answer_type == 'boolean':
        return {'true', 'false'}
    if q.answer_type in ('choice', 'multi_choice'):
        return {o.id for o in q.options if o.id != 'defer'}
    return set()


def condition_values(child: Question, parent: Question) -> set[str] | None:
    raw = child.show_if
    allowed = allowed_answers(parent)
    if not raw or not allowed:
        return None
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        value = raw
    if isinstance(value, str):
        value = [value]
    elif isinstance(value, bool):
        value = [str(value).lower()]
    if not isinstance(value, list) or not value or any(not isinstance(v, str) for v in value):
        return None
    values = set(value)
    return values if values <= allowed else None


def condition_status(state: ProjectState, question: Question, trail=frozenset()) -> tuple[str, str | None]:
    """active / waiting / false / invalid; only substantive approvals satisfy conditions."""
    if not question.depends_on:
        return ('invalid', 'Condition has no parent question.') if question.show_if else ('active', None)
    if question.id in trail:
        return 'invalid', 'Circular question dependency.'
    parent = next((q for q in state.questions if q.id == question.depends_on), None)
    if parent is None:
        return 'invalid', 'Parent question not found.'
    values = condition_values(question, parent)
    if values is None:
        return 'invalid', 'Condition must name valid parent option IDs (JSON array) or boolean values.'
    inherited, reason = condition_status(state, parent, trail | {question.id})
    if inherited != 'active':
        return inherited, reason
    decision = next((d for d in reversed(state.decisions) if d.question_id == parent.id), None)
    if not decision or decision.action != 'approve' or parent.status != 'answered':
        return 'waiting', 'Waiting for an approved parent answer.'
    answer = decision.answer
    selected = set(answer) if isinstance(answer, list) else {str(answer).lower() if isinstance(answer, bool) else str(answer)}
    if selected & values:
        return 'active', None
    if any(v.startswith('other:') for v in selected):
        return 'waiting', 'Custom parent answer needs clarification before selecting a branch.'
    return 'false', 'Parent answer makes this question irrelevant.'


def not_applicable_ids(state: ProjectState) -> set[str]:
    """Unresolved candidate fields only, and only when every question is explicitly false.
    Never erase a confirmed requirement or one independently requested in the source.
    """
    result = set()
    for r in state.requirements:
        if r.status == 'confirmed' or r.source != 'ai_suggestion':
            continue
        questions = [q for q in state.questions if r.id in q.requirement_ids]
        if questions and all(q.depends_on and condition_status(state, q)[0] == 'false' for q in questions):
            result.add(r.id)
    return result
