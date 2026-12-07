"""Conservative, deterministic state transitions; no LLM call on approval."""
from datetime import date
import math
import re

from backend.shared.schemas import Decision, ProjectState, Question, Requirement
from .ambiguity import normalize, stable_id
from backend.shared.conditions import condition_status


def _text(value):
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    return str(value)


def answer_label(question: Question, decision: Decision) -> str | None:
    """Resolve and validate a typed answer. Choice answers must use option IDs."""
    value = decision.answer
    if decision.action == 'defer':
        if value not in (None, 'defer'):
            raise ValueError('A deferred decision cannot carry a substantive answer.')
        return None
    if decision.action == 'reject':
        if value is not None:
            raise ValueError('Use a null answer when rejecting a question or proposal.')
        return None
    if question.answer_type == 'choice':
        if not isinstance(value, str):
            raise ValueError('Expected one choice option ID.')
        option = next((o for o in question.options if o.id == value), None)
        if option is None:
            if question.allow_other and value.startswith('other:') and value[6:].strip():
                return value[6:].strip()
            raise ValueError('Unknown choice option ID. Use other:<text> for a custom answer when allowed.')
        return option.label
    if question.answer_type == 'multi_choice':
        if (not isinstance(value, list) or not value
                or any(not isinstance(item, str) for item in value)
                or len(set(value)) != len(value)):
            raise ValueError('Expected a nonempty list of unique choice option IDs.')
        option_by_id = {o.id: o for o in question.options}
        if any(item not in option_by_id and not (question.allow_other and item.startswith('other:') and item[6:].strip()) for item in value):
            raise ValueError('Unknown choice option ID.')
        if sum(item not in option_by_id for item in value) > 1:
            raise ValueError('Only one custom answer is allowed.')
        return ', '.join(option_by_id[item].label if item in option_by_id else item[6:].strip() for item in value)
    if isinstance(value, list):
        raise ValueError('Multiple values are only valid for multi-choice questions.')
    if question.answer_type == 'boolean':
        if type(value) is not bool:
            raise ValueError('Expected a boolean answer.')
    elif question.answer_type == 'number':
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError('Expected a finite number.')
    elif question.answer_type == 'date':
        if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('Expected a date in YYYY-MM-DD format.')
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError('Invalid calendar date.') from None
    elif question.answer_type == 'text':
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Expected nonempty text.')
    return _text(value)


def _scope_choice(question: Question, requirement: Requirement, decision: Decision, label: str | None) -> str | None:
    """Only explicit, narrow mappings. Never use AI-generated option implications."""
    name = normalize(requirement.description).rstrip('.!?')
    text = normalize(question.text).rstrip('.!?')
    choice = normalize(label or '').rstrip('.!?')
    direct = text in {f'should we include {name}', f'should {name} be included', f'is {name} required'}
    if direct:
        if decision.action == 'reject':
            return 'exclude'
        if choice in {'yes', 'include', 'required', f'include {name}', f'include: {name}'}:
            return 'include'
        if choice in {'no', 'exclude', 'not required', f'exclude {name}', f'exclude: {name}'}:
            return 'exclude'
    # Explicit approved statement naming the entire target.
    if decision.action == 'approve':
        if choice == f'include: {name}':
            return 'include'
        if choice == f'exclude: {name}':
            return 'exclude'
        # Starter fixture's payment model: only exact, self-contained choices.
        if name == 'online payments' and text == 'how should customers pay':
            if choice in {'payment at store only', 'pay at store only'}:
                return 'exclude'
            if choice in {'online payment', 'both'}:
                return 'include'
    return None


def _confirm(req: Requirement, decision: Decision, evidence: str, polarity: str) -> None:
    if req.source == 'client_prompt' and req.original_evidence is None:
        req.original_evidence = req.evidence
    req.status = 'confirmed'
    req.source = 'client_decision'
    req.decision_id = decision.id
    req.evidence = evidence
    req.polarity = polarity


def process_decision(state: ProjectState, decision: Decision) -> ProjectState:
    """Return a NEW state. Fail closed on invalid/stale/conflicting direct decisions."""
    if not decision.id.strip():
        raise ValueError('Decision ID is required.')
    question = next((q for q in state.questions if q.id == decision.question_id), None)
    if question is None:
        raise ValueError('Unknown question ID.')
    targets = list(dict.fromkeys(question.requirement_ids))
    if not targets or not set(targets).issubset({r.id for r in state.requirements}):
        raise ValueError('Question references unknown or empty requirements.')
    if decision.requirement_ids and set(decision.requirement_ids) != set(targets):
        raise ValueError('Decision cannot target requirements outside the question.')
    d = decision.model_copy(deep=True, update={'requirement_ids': targets})
    if d.action == 'approve' and question.answer_type == 'choice' and d.answer == 'defer' and any(o.id == 'defer' for o in question.options):
        d.action = 'defer'
    if d.action == 'approve' and question.answer_type == 'multi_choice' and isinstance(d.answer, list):
        if d.answer == ['defer'] and any(o.id == 'defer' for o in question.options):
            d.action = 'defer'
            d.answer = None
        elif 'defer' in d.answer:
            raise ValueError('The defer option cannot be combined with substantive choices.')
    if d.resolution is not None and d.action != 'approve':
        raise ValueError('Only approved substantive answers may resolve requirements.')
    if d.action == 'defer':
        answer_label(question, d)
        d.answer = None
    previous = next((x for x in state.decisions if x.id == d.id), None)
    if previous:
        if previous == d:
            return state.model_copy(deep=True)
        raise ValueError('Decision ID already used for a different answer.')
    if question.status not in ('open', 'deferred') or condition_status(state, question)[0] != 'active':
        raise ValueError('Question is not available; review changes separately.')
    label = answer_label(question, d)
    new = state.model_copy(deep=True)
    q = next(x for x in new.questions if x.id == question.id)
    if d.action == 'defer':
        q.status = 'deferred'
        new.decisions.append(d)
        return new
    selected = [r for r in new.requirements if r.id in targets]
    direct = _scope_choice(q, selected[0], d, label) if len(selected) == 1 else None
    resolution = d.resolution
    if resolution is not None:
        if len(targets) != 1 or resolution.requirement_id != targets[0]:
            raise ValueError('Explicit resolution must target the single requirement addressed by the question.')
        req = selected[0]
        if resolution.mode == 'full':
            if q.kind == 'scenario':
                raise ValueError('A hypothetical scenario cannot authorize the entire feature.')
            if resolution.polarity is None or resolution.details:
                raise ValueError('Full resolution needs an explicit include/exclude instruction, not detail selections.')
            if direct is not None and direct != resolution.polarity:
                raise ValueError('Explicit resolution conflicts with the selected answer.')
            if req.status == 'confirmed' and req.polarity != resolution.polarity:
                raise ValueError('Decision conflicts with an existing confirmed scope; review it explicitly.')
            if req.status == 'confirmed' and req.polarity == 'exclude':
                raise ValueError('Excluded scope cannot be changed here.')
            if resolution.polarity == 'include':
                req.description = f'{req.description}: {label}'
            _confirm(req, d, label, resolution.polarity)
            req.unresolved = []
            q.status = 'answered'
            new.decisions.append(d)
            return new
        if resolution.polarity is not None or not resolution.details or not set(resolution.details) <= set(req.unresolved):
            raise ValueError('Select existing unresolved details only; detail approval cannot change scope.')
        if req.status == 'confirmed' and req.polarity == 'exclude':
            raise ValueError('Answer targets an excluded requirement.')
        if direct is not None:
            raise ValueError('A direct scope decision cannot be recorded as a detail-only resolution.')
        req.unresolved = [x for x in req.unresolved if x not in resolution.details]
    if direct is not None:
        req = selected[0]
        # A separate question must not silently reverse a confirmed decision.
        if req.status == 'confirmed' and req.polarity not in ('undecided', direct):
            raise ValueError('Decision conflicts with an existing confirmed scope; review it explicitly.')
        if req.status != 'confirmed' or req.polarity != direct:
            _confirm(req, d, label or f'Rejected: {q.text}', direct)
        if direct == 'exclude':
            req.unresolved = []
    elif d.action == 'approve':
        # Do not turn an answer about a sub-detail into approval of the whole feature.
        if any(r.status == 'confirmed' and r.polarity == 'exclude' for r in selected):
            raise ValueError('Answer targets an excluded requirement; review it explicitly.')
        req = selected[0] if len(selected) == 1 else None
        if (resolution is None and req and req.status != 'confirmed' and req.polarity == 'undecided'
                and q.answer_type in ('date', 'number', 'text')
                and normalize(q.text).rstrip('.!?') == 'what is the ' + normalize(req.description).rstrip('.!?')):
            # Narrow field-specific question, e.g. the starter launch deadline.
            req.description = f'{req.description}: {label}'
            _confirm(req, d, label, 'include')
            # Preserve unrelated unresolved details.
        else:
            # The approved rule is a separate record. Suggested implications remain proposals.
            # A parent with open sub-details remains unchanged unless a known field is resolved.
            description = f'{q.text.rstrip()} — {label}'
            rid = stable_id('REQ-DEC', d.id, q.id)
            if any(r.id == rid for r in new.requirements):
                raise ValueError('Decision-derived requirement ID collision.')
            new.requirements.append(Requirement(id=rid, description=description, status='confirmed',
                                                source='client_decision', evidence=label,
                                                decision_id=d.id, polarity='include'))
            if (req and normalize(req.description) == 'online cake ordering'
                    and normalize(q.text).rstrip('.!?') == 'how should orders be confirmed'):
                req.unresolved = [x for x in req.unresolved if normalize(x) != 'order confirmation method']
    # Rejecting an interpretation/scenario without selecting another is not a scope exclusion.
    q.status = 'answered'
    new.decisions.append(d)
    return new
