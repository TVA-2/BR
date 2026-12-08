import json
from collections import defaultdict
from .models import (RequirementInput, QuestionSet, AdaptiveQuestionSet, Answer,
                     ClarificationQuestion)
from backend.shared.llm_client import generate_structured
from .prompts import QUESTION_PROMPT, ADAPTIVE_PROMPT

MAX_INITIAL_QUESTIONS = 8
MAX_FOLLOWUPS = 5


def _priority_rank(priority: str) -> int:
    return {'high': 0, 'medium': 1, 'low': 2}.get(priority, 3)


def _target_requirements(requirements: list[RequirementInput], include_confirmed_details: bool = False) -> list[RequirementInput]:
    return [r for r in requirements if r.polarity != 'exclude' and (r.status in {'unclear', 'missing'} or (include_confirmed_details and r.status == 'confirmed' and r.unresolved))]


def generate_questions(original_prompt: str, requirements: list[RequirementInput], *, include_confirmed_details: bool = False) -> QuestionSet:
    """Create a minimum, prioritized clarification set from existing requirement records."""
    if not original_prompt.strip():
        raise ValueError('Original client prompt cannot be empty.')
    targets = _target_requirements(requirements, include_confirmed_details)
    if not targets:
        return QuestionSet(questions=[], coverage_notes=['No unclear or missing requirements were supplied.'])
    payload = {
        'original_prompt': original_prompt,
        'requirements': [r.model_dump() for r in targets],
        'confirmed_requirements': [r.model_dump() for r in requirements if r.status == 'confirmed'],
    }
    result = generate_structured(QUESTION_PROMPT + json.dumps(payload, ensure_ascii=False), QuestionSet)
    return validate_initial_questions(result, targets)


def validate_initial_questions(result: QuestionSet, targets: list[RequirementInput]) -> QuestionSet:
    valid_ids = {r.id for r in targets}
    seen = set()
    clean = []
    for q in result.questions:
        # Reject hallucinated requirement references and duplicate question IDs.
        if q.id in seen or not q.requirement_ids or not set(q.requirement_ids).issubset(valid_ids):
            continue
        seen.add(q.id)
        if q.answer_type in {'single_choice', 'multi_choice'} and len(q.options) < 2:
            continue
        clean.append(q)
    clean.sort(key=lambda q: _priority_rank(q.priority))
    notes = list(result.coverage_notes)
    if len(clean) > MAX_INITIAL_QUESTIONS:
        notes.append(f'{len(clean) - MAX_INITIAL_QUESTIONS} lower-priority questions deferred.')
    return QuestionSet(questions=clean[:MAX_INITIAL_QUESTIONS], coverage_notes=notes)


def generate_adaptive_questions(
    original_prompt: str,
    requirements: list[RequirementInput],
    previous_questions: list[ClarificationQuestion],
    answers: list[Answer],
    *, include_confirmed_details: bool = False,
    followup_requirement_ids: set[str] | None = None,
) -> AdaptiveQuestionSet:
    """Generate follow-ups only; never mutate or auto-confirm requirements."""
    if not answers:
        return AdaptiveQuestionSet(explanation='No answers supplied; no adaptive questions generated.')
    question_by_id = {q.id: q for q in previous_questions}
    valid_answers = [a for a in answers if a.question_id in question_by_id]
    if not valid_answers:
        raise ValueError('No answers match a known clarification question.')
    payload = {
        'original_prompt': original_prompt,
        'requirements': [r.model_dump() for r in requirements],
        'previous_questions': [q.model_dump() for q in previous_questions],
        'answers': [a.model_dump() for a in valid_answers],
        'followup_requirement_ids': sorted(followup_requirement_ids or []),
    }
    result = generate_structured(ADAPTIVE_PROMPT + json.dumps(payload, ensure_ascii=False), AdaptiveQuestionSet)
    valid_ids = {r.id for r in _target_requirements(requirements, include_confirmed_details)}
    valid_ids |= {r.id for r in requirements if r.id in (followup_requirement_ids or set()) and r.polarity != 'exclude'}
    answered_ids = {a.question_id for a in valid_answers}
    clean = []
    seen = set()
    for q in result.questions:
        if q.id in seen or q.id in answered_ids or not q.requirement_ids:
            continue
        if not set(q.requirement_ids).issubset(valid_ids):
            continue
        if q.answer_type in {'single_choice', 'multi_choice'} and len(q.options) < 2:
            continue
        seen.add(q.id)
        clean.append(q)
    clean.sort(key=lambda q: _priority_rank(q.priority))
    result.questions = clean[:MAX_FOLLOWUPS]
    # The clarification agent reports candidate coverage only; decision engine owns status changes.
    result.resolved_requirement_ids = [x for x in result.resolved_requirement_ids if x in valid_ids]
    result.still_unclear_requirement_ids = [x for x in result.still_unclear_requirement_ids if x in valid_ids]
    return result
