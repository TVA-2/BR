"""Derive scope boundaries from the registry, never from option implications."""
from backend.shared.schemas import ProjectState, SemanticLock, Requirement
from .ambiguity import normalize, stable_id
from .approvals import answer_label, _scope_choice, _field_resolution
from backend.shared.conditions import not_applicable_ids, condition_status


def _supported(state: ProjectState, req: Requirement) -> bool:
    if req.source == 'client_prompt':
        return bool(req.evidence and req.evidence.strip() and req.evidence in state.original_prompt)
    if req.source != 'client_decision' or not req.decision_id:
        return False
    decision = next((d for d in state.decisions if d.id == req.decision_id), None)
    if not decision or decision.action == 'defer':
        return False
    q = next((q for q in state.questions if q.id == decision.question_id and q.status == 'answered'), None)
    if not q or set(decision.requirement_ids) != set(q.requirement_ids):
        return False
    try:
        label = answer_label(q, decision)
    except ValueError:
        return False
    if req.id == stable_id('REQ-DEC', decision.id, q.id):
        return (decision.action == 'approve' and req.polarity == 'include' and req.evidence == label
                and req.description == f'{q.text.rstrip()} — {label}')
    if req.id not in decision.requirement_ids:
        return False
    resolution = decision.resolution
    if resolution and resolution.mode == 'full' and resolution.requirement_id == req.id:
        return (decision.action == 'approve' and q.kind != 'scenario'
                and resolution.polarity == req.polarity and req.evidence == label
                and (req.polarity == 'exclude' or req.description.endswith(': ' + label)))
    if _scope_choice(q, req, decision, label) == req.polarity:
        return req.evidence == (label or f'Rejected: {q.text}')
    if decision.action == 'approve' and req.polarity == 'include' and req.evidence == label:
        # Reconstruct the pre-resolution field to validate the same automatic
        # rule used by the decision engine (including paraphrased dates).
        suffix = ': ' + label
        if not req.description.endswith(suffix):
            return False
        field = req.description[:-len(suffix)]
        original = req.model_copy(update={'description': field, 'status': 'unclear', 'polarity': 'undecided', 'unresolved': []})
        return _field_resolution(q, original, decision, label) is not None
    return False


def _active_rule(state: ProjectState, req: Requirement) -> bool:
    # A decision-derived rule about an optional workflow is not an unconditional
    # build instruction until its parent scope is confirmed and included.
    if req.source != 'client_decision' or not req.decision_id:
        return True
    d = next((d for d in state.decisions if d.id == req.decision_id), None)
    if not d or req.id != stable_id('REQ-DEC', d.id, d.question_id):
        return True
    return all(any(r.id == rid and r.status == 'confirmed' and r.polarity == 'include'
                   and _supported(state, r) for r in state.requirements)
               for rid in d.requirement_ids)


def get_semantic_lock(state: ProjectState) -> SemanticLock:
    lock = SemanticLock()
    groups = {}
    inactive = not_applicable_ids(state)
    for r in state.requirements:
        if r.id in inactive:
            continue
        # Conditional decision-derived rules are irrelevant once parent scope is explicitly excluded.
        d = next((d for d in state.decisions if d.id == r.decision_id), None)
        if d and r.id == stable_id('REQ-DEC', d.id, d.question_id) and any(
            x.id in d.requirement_ids and x.status == 'confirmed' and x.polarity == 'exclude' and _supported(state, x)
            for x in state.requirements
        ):
            continue
        groups.setdefault(normalize(r.description), []).append(r)
    for records in groups.values():
        # Conflicting records with the same normalized description remain unresolved.
        confirmed = [r for r in records if r.status == 'confirmed' and r.polarity in ('include', 'exclude') and _supported(state, r) and _active_rule(state, r)]
        polarities = {r.polarity for r in confirmed}
        if len(polarities) != 1:
            lock.requires_approval.append(records[0].description)
            continue
        req = confirmed[0]
        if req.polarity == 'include':
            lock.must_implement.append(req.description)
            for r in records:
                if r.polarity != 'exclude':
                    lock.requires_approval.extend(f'{req.description}: {detail}' for detail in r.unresolved)
        else:
            lock.must_not_implement.append(req.description)
    # Remaining/deferred questions are visible even when the parent feature is confirmed.
    # Explicit exclusions suppress questions linked solely to excluded features.
    excluded = {r.id for r in state.requirements if r.description in lock.must_not_implement and r.polarity == 'exclude'}
    for q in state.questions:
        if q.status in ('open', 'deferred') and condition_status(state, q)[0] == 'active' and not (q.requirement_ids and set(q.requirement_ids).issubset(excluded)):
            lock.requires_approval.append(q.text)
    for field in ('must_implement', 'must_not_implement', 'requires_approval'):
        setattr(lock, field, list(dict.fromkeys(getattr(lock, field))))
    return lock
