"""Merge generated questions without losing the questions used by decisions."""
import hashlib
import json
from backend.shared.conditions import condition_status, not_applicable_ids
from backend.shared.schemas import ProjectState, Question, Dependency


def question_key(q: Question):
    return (' '.join(q.text.casefold().split()).rstrip('?.!'), tuple(sorted(set(q.requirement_ids))))


def merge_questions(state: ProjectState, candidates: list[Question]) -> None:
    """Preserve history, assign collision-safe IDs and remap same-batch dependencies."""
    existing = {q.id: q for q in state.questions}
    keys = {question_key(q): q for q in state.questions}
    valid = {r.id for r in state.requirements}
    remap = {}
    additions = []
    ambiguous = {q.id for q in candidates if sum(x.id == q.id for x in candidates) > 1}
    for raw in candidates:
        q = raw.model_copy(deep=True)
        key = question_key(q)
        if (not q.id.strip() or not q.text.strip() or not q.requirement_ids
                or not set(q.requirement_ids).issubset(valid) or q.id in ambiguous):
            continue
        if q.answer_type in {'choice', 'multi_choice'} and (len(q.options) < 2 or len({o.id for o in q.options}) != len(q.options)):
            continue
        if key in keys:
            prior = keys[key]
            # An identical question can be reused as a parent only when its option IDs agree.
            if {(o.id,o.label) for o in prior.options} == {(o.id,o.label) for o in q.options}:
                remap[q.id] = prior.id
            elif q.id != prior.id:
                remap[q.id] = 'UNRESOLVED-' + q.id
            continue
        old = q.id
        if old in existing:
            digest = hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()[:16]
            q.id = f'Q-{digest}'
            if q.id in existing:
                continue
        remap[old] = q.id
        q.status = 'open'
        additions.append(q)
        existing[q.id] = q
        keys[key] = q
    for q in additions:
        if q.depends_on in ambiguous:
            q.depends_on = 'UNRESOLVED-' + q.depends_on
        elif q.depends_on in remap:
            q.depends_on = remap[q.depends_on]
        state.questions.append(q)


def valid_dependencies(state: ProjectState, candidates: list[Dependency]) -> list[Dependency]:
    ids = {r.id for r in state.requirements}
    seen = set()
    result = []
    for d in candidates:
        key = (d.prerequisite_id, d.dependent_id, d.kind, d.condition)
        if d.prerequisite_id in ids and d.dependent_id in ids and d.prerequisite_id != d.dependent_id and key not in seen:
            seen.add(key)
            result.append(d.model_copy(deep=True))
    return result


def prepare_ranking(state: ProjectState) -> ProjectState:
    copy = state.model_copy(deep=True)
    by_id = {r.id: r for r in copy.requirements}
    excluded = {r.id for r in copy.requirements if r.status == 'confirmed' and r.polarity == 'exclude'}
    full = {r.id for r in copy.requirements if r.status == 'confirmed' and r.polarity == 'include' and not r.unresolved}
    for q in copy.questions:
        if q.status == 'answered':
            continue
        status, reason = condition_status(copy, q)
        q.condition_issue = reason
        targets = set(q.requirement_ids)
        unavailable = status != 'active' or bool(targets and targets <= excluded)
        # A conditional detail may be relevant even after the parent scope is settled.
        if (not q.depends_on and q.kind == 'clarification' and q.resolution_hint != 'detail'
                and targets and targets <= full):
            unavailable = True
            q.condition_issue = 'Linked requirements are already fully resolved.'
        if targets and targets <= excluded:
            q.condition_issue = 'Linked scope is explicitly excluded.'
        if q.id.startswith('REVIEW-') and q.status != 'deferred':
            covered = {rid for other in copy.questions
                       if other.id != q.id and not other.id.startswith('REVIEW-')
                       and other.status != 'answered'
                       and condition_status(copy, other)[0] == 'active'
                       for rid in other.requirement_ids}
            if targets and targets <= covered:
                unavailable = True
                q.condition_issue = 'Replaced by a more specific generated question.'
        # Deferred status is historical, not terminal. Keep it visible when eligible.
        if unavailable:
            q.status = 'inactive'
            q.priority = 0
        elif q.status != 'deferred':
            latest = next((d for d in reversed(copy.decisions) if d.question_id == q.id), None)
            q.status = 'deferred' if latest and latest.action == 'defer' else 'open'
    return copy


def apply_ranking(state: ProjectState, ranked: list[Question]) -> None:
    # Person 2 contract: return ALL applicable open questions, not only the first N.
    current = {q.id: q for q in state.questions if q.status == 'open'}
    selected = []
    seen = set()
    for candidate in ranked:
        q = current.get(candidate.id)
        if q is not None and q.id not in seen and candidate.status == 'open':
            q.priority = candidate.priority
            selected.append(q)
            seen.add(q.id)
    rest = []
    for q in state.questions:
        if q.id in seen:
            continue
        if q.status == 'open':
            q.status = 'inactive'
            q.priority = 0
        rest.append(q)
    state.questions = selected + rest
