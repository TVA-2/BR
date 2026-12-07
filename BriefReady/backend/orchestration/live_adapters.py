"""Adapters between Person 2's question-intelligence models and shared contracts.

Person 2 intentionally owns a richer, standalone question schema. The API and
Person 3 use backend.shared.schemas, so this module is the single translation
boundary. It never confirms requirements or invents hard dependencies.
"""
from __future__ import annotations

from typing import Any
from backend.shared.conditions import not_applicable_ids
from backend.decision_engine.approvals import answer_label

from backend.shared.schemas import (
    Decision,
    Dependency,
    Option,
    ProjectState,
    Question,
)

_PRIORITY = {"high": 5.0, "medium": 3.0, "low": 1.0}
_ANSWER_TYPES = {
    "single_choice": "choice",
    "multi_choice": "multi_choice",
    "short_text": "text",
    "long_text": "text",
    "yes_no": "boolean",
    "number": "number",
    "date": "date",
}
_DEFER_LABELS = {
    "defer", "not sure", "not sure yet", "not decided", "not decided yet",
    "undecided", "decide later", "i don't know", "i do not know",
}


def _normalise(value: str) -> str:
    return " ".join(value.casefold().strip().split()).rstrip(".!?")


def _shared_question(candidate: Any) -> Question | None:
    """Convert a Person 2 ClarificationQuestion into the shared Question model."""
    answer_type = _ANSWER_TYPES.get(candidate.answer_type)
    if answer_type is None:
        # Do not silently misrepresent an unsupported control type.
        return None

    options: list[Option] = []
    seen_ids: set[str] = set()
    for item in candidate.options:
        label = item.label.strip()
        value = item.value.strip()
        if not label or not value:
            continue
        option_id = "defer" if _normalise(label) in _DEFER_LABELS or _normalise(value) in _DEFER_LABELS else value
        if option_id in seen_ids:
            continue
        seen_ids.add(option_id)
        options.append(Option(id=option_id, label="Not decided yet" if option_id == "defer" else label))

    if answer_type in {"choice", "multi_choice"} and len(options) < 2:
        return None

    priority = _PRIORITY.get(candidate.priority, 1.0)
    return Question(
        id=candidate.id,
        requirement_ids=list(dict.fromkeys(candidate.requirement_ids)),
        text=candidate.question.strip(),
        kind="clarification",
        answer_type=answer_type,
        options=options,
        why=candidate.rationale.strip(),
        impact=int(priority),
        risk=int(priority),
        effort=1 if candidate.priority == "high" else 2 if candidate.priority == "medium" else 3,
        priority=priority,
        required=candidate.required,
        allow_other=candidate.allow_other,
        depends_on=candidate.depends_on,
        show_if=candidate.show_if,
        resolution_hint=candidate.resolution_hint,
    )


def generate_clarification_questions(state: ProjectState) -> tuple[list[Question], list[str]]:
    """Call Person 2's initial question generator and translate its result."""
    from backend.clarification_engine.engine import generate_questions
    from backend.clarification_engine.models import RequirementInput

    requirements = [RequirementInput.model_validate(r.model_dump()) for r in state.requirements]
    result = generate_questions(state.original_prompt, requirements, include_confirmed_details=True)
    questions = [q for item in result.questions if (q := _shared_question(item)) is not None]
    return questions, list(result.coverage_notes)


def _person2_question(question: Question):
    """Translate a stored shared clarification question back for adaptive follow-ups."""
    from backend.clarification_engine.models import ClarificationQuestion, QuestionOption

    reverse = {
        "choice": "single_choice",
        "multi_choice": "multi_choice",
        "text": "long_text",
        "boolean": "yes_no",
        "number": "number",
        "date": "date",
    }
    answer_type = reverse.get(question.answer_type)
    if answer_type is None:
        return None
    priority = "high" if question.priority >= 4 else "medium" if question.priority >= 2 else "low"
    return ClarificationQuestion(
        id=question.id,
        requirement_ids=question.requirement_ids,
        question=question.text,
        rationale=question.why,
        priority=priority,
        answer_type=answer_type,
        options=[QuestionOption(label=o.label, value=o.id) for o in question.options],
        required=question.required,
        allow_other=question.allow_other,
        depends_on=question.depends_on,
        show_if=question.show_if,
        resolution_hint=question.resolution_hint,
    )


def generate_adaptive_clarification_questions(
    state: ProjectState, decision: Decision
) -> tuple[list[Question], list[str]]:
    """Generate only follow-ups relevant to a newly accepted clarification answer."""
    if decision.action != "approve" or decision.answer is None:
        return [], []

    answered = next((q for q in state.questions if q.id == decision.question_id), None)
    if answered is None:
        return [], []

    from backend.clarification_engine.engine import generate_adaptive_questions
    from backend.clarification_engine.models import Answer, RequirementInput

    previous = [converted for q in state.questions
                if (converted := _person2_question(q)) is not None]
    previous_ids = {q.id for q in previous}
    history = []
    for d in state.decisions:
        if d.action != 'approve' or d.answer is None or d.question_id not in previous_ids:
            continue
        q = next(q for q in state.questions if q.id == d.question_id)
        if isinstance(d.answer, bool):
            value = 'true' if d.answer else 'false'
        elif isinstance(d.answer, list):
            value = d.answer
        else:
            value = str(d.answer)
        history.append(Answer(question_id=d.question_id, value=value, label=answer_label(q, d)))
    inactive = not_applicable_ids(state)
    requirements = [RequirementInput.model_validate(r.model_dump()) for r in state.requirements
                    if r.id not in inactive]
    followup_ids = {r.id for r in requirements if r.id in answered.requirement_ids and r.polarity != 'exclude'}
    if not history or (not followup_ids and not any(r.polarity != 'exclude' and (r.status != 'confirmed' or r.unresolved) for r in requirements)):
        return [], []
    result = generate_adaptive_questions(
        state.original_prompt, requirements, previous_questions=previous,
        answers=history, include_confirmed_details=True, followup_requirement_ids=followup_ids,
    )
    questions = [q for item in result.questions if (q := _shared_question(item)) is not None]
    fully_confirmed = {r.id for r in requirements if r.status == 'confirmed' and not r.unresolved and r.polarity == 'include'}
    for q in questions:
        if set(q.requirement_ids) <= fully_confirmed:
            q.resolution_hint = 'detail'
    notes = [result.explanation] if result.explanation and not questions else []
    return questions, notes


def map_explicit_question_dependencies(state: ProjectState) -> list[Dependency]:
    """Map only explicit Person 2 depends_on links to conditional requirement edges.

    These are not treated as hard implementation prerequisites. No dependency is
    inferred merely because two requirements appear related in natural language.
    """
    by_question = {q.id: q for q in state.questions}
    edges: list[Dependency] = []
    seen: set[tuple[str, str, str | None]] = set()
    for child in state.questions:
        if not child.depends_on:
            continue
        parent = by_question.get(child.depends_on)
        if parent is None:
            continue
        condition = child.show_if or f"Question {child.id} is conditional on {parent.id}."
        for prerequisite_id in parent.requirement_ids:
            for dependent_id in child.requirement_ids:
                if prerequisite_id == dependent_id:
                    continue
                key = (prerequisite_id, dependent_id, condition)
                if key in seen:
                    continue
                seen.add(key)
                edges.append(Dependency(
                    prerequisite_id=prerequisite_id,
                    dependent_id=dependent_id,
                    condition=condition,
                    kind="conditional",
                ))
    return edges


def rank_all_open_questions(state: ProjectState) -> list[Question]:
    """Deterministically rank every open question; never drop the tail silently."""
    open_questions = [q.model_copy(deep=True) for q in state.questions if q.status == "open"]
    # Count distinct reachable unresolved requirements, not repeated edges or cycles.
    unresolved = {r.id for r in state.requirements if r.polarity != 'exclude' and (r.status != 'confirmed' or r.unresolved)} - not_applicable_ids(state)
    edges = {}
    for d in state.dependencies:
        edges.setdefault(d.prerequisite_id, set()).add(d.dependent_id)
    for q in open_questions:
        roots = set(q.requirement_ids)
        visited = set(roots)
        pending = list(roots)
        while pending:
            for rid in edges.get(pending.pop(), set()) - visited:
                visited.add(rid)
                pending.append(rid)
        downstream = len((visited - roots) & unresolved)
        q.priority = (downstream + 1) * q.impact * q.risk / max(q.effort, 1)
    return sorted(open_questions, key=lambda q: (-q.priority, -q.impact, -q.risk, q.effort, q.id))


def coverage_questions(state: ProjectState) -> list[Question]:
    """Offer a human review for gaps the capped LLM output missed.

    Waiting conditional questions count as coverage; invalid links do not. Never
    add an unconditional question for a candidate known to be not applicable.
    """
    from backend.shared.conditions import condition_status
    from backend.decision_engine.ambiguity import stable_id
    inactive = not_applicable_ids(state)
    covered = {rid for q in state.questions
               if q.status != 'answered' and condition_status(state, q)[0] in ('active', 'waiting')
               for rid in q.requirement_ids}
    questions = []
    for r in state.requirements:
        if len(questions) >= 8:
            break
        if r.id in inactive or r.id in covered or r.polarity == 'exclude' or (r.status == 'confirmed' and not r.unresolved):
            continue
        # One stable review question per requirement; history remains intact.
        detail = r.status == 'confirmed'
        text = f'Review remaining details for {r.description}' if detail else f'What should the brief record for {r.description}?'
        questions.append(Question(id=stable_id('REVIEW', r.id), requirement_ids=[r.id],
                                  text=text, answer_type='text', resolution_hint='detail' if detail else 'field',
                                  impact=3, risk=3, effort=2,
                                  why='A remaining requirement has no usable clarification question. Record an answer or defer.'))
    return questions
