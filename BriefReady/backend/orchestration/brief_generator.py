"""Deterministic output: no AI-added scope, prices, dates or tech stack."""
import html
import hashlib
import json
from backend.shared.conditions import not_applicable_ids
from backend.shared.schemas import ProjectState, SemanticLock, Deliverable, ProjectBrief


def build_brief(state: ProjectState, lock: SemanticLock) -> ProjectBrief:
    deliverables = []
    inactive = not_applicable_ids(state)
    approved = set(lock.must_implement)
    excluded = set(lock.must_not_implement)
    ready_ids = {r.id for r in state.requirements if r.description in approved
                 and r.status == 'confirmed' and r.polarity == 'include' and not r.unresolved}
    pending_ids = {rid for q in state.questions if q.status in ('open', 'deferred') for rid in q.requirement_ids}
    ready_ids.difference_update(pending_ids)
    # Hard prerequisite chains propagate blockers (including cycles, handled below).
    changed = True
    while changed:
        changed = False
        for d in state.dependencies:
            if d.kind == 'hard' and d.dependent_id in ready_ids and d.prerequisite_id not in ready_ids:
                ready_ids.remove(d.dependent_id)
                changed = True
    # Build a conservative topological order; cycles and their dependents stay blocked.
    remaining = set(ready_ids)
    ordered = []
    while remaining:
        eligible = [r.id for r in state.requirements if r.id in remaining and not any(
            d.kind == 'hard' and d.dependent_id == r.id and d.prerequisite_id in remaining
            for d in state.dependencies)]
        if not eligible:
            break
        ordered.extend(eligible)
        remaining.difference_update(eligible)
    ready_ids.difference_update(remaining)
    for r in state.requirements:
        if r.id in inactive or (r.description in excluded and r.polarity == 'exclude'):
            continue
        ready = r.id in ready_ids
        criteria = []
        if ready:
            criteria.append('Verify that the delivered functionality matches this approved requirement and does not exceed its approved scope.')
            if r.evidence:
                criteria.append(f'Keep traceability to the recorded source evidence: {r.evidence}')
            if r.decision_id:
                criteria.append(f'Keep traceability to client decision {r.decision_id}.')
        else:
            criteria.append('Do not treat this item as implementation-ready until its open decisions and evidence are resolved.')
        deliverables.append(Deliverable(description=r.description, requirement_ids=[r.id],
                                        status='ready' if ready else 'blocked', acceptance_criteria=criteria))
    by_id = {r.id: r for r in state.requirements}
    plan = ['Review the client request, evidence and approved scope before implementation.']
    if lock.requires_approval or any(d.status == 'blocked' for d in deliverables):
        plan.append('Resolve open decisions and blocked items before implementing their affected scope.')
    plan.extend(f'Implement and verify {rid}: {by_id[rid].description}' for rid in ordered if rid in ready_ids)
    plan.append('Review acceptance checks and confirm the implementation respects all explicit exclusions.')
    questions = [q for q in state.questions if q.status in ('open', 'deferred')]
    brief = ProjectBrief(project_id=state.project_id, original_prompt=state.original_prompt,
                         requirements=state.requirements, decisions=state.decisions, open_questions=questions,
                         dependencies=state.dependencies, clarification_notes=state.clarification_notes,
                         deliverables=deliverables, implementation_plan=plan, semantic_lock=lock, markdown='',
                         not_applicable_requirement_ids=sorted(inactive), edited_markdown=state.edited_markdown)
    brief.markdown = render_markdown(brief)
    base = hashlib.sha256(brief.markdown.encode('utf-8')).hexdigest()
    brief.edited_markdown_stale = state.edited_markdown is not None and state.edited_markdown_base != base
    brief.draft_revision = hashlib.sha256(json.dumps([base, state.edited_markdown, state.edited_markdown_base], ensure_ascii=False).encode('utf-8')).hexdigest()
    return brief


def _safe(text):
    # Preserve content as display text; avoid raw HTML or Markdown links from client input.
    s = html.escape(str(text), quote=False)
    for c in '\\`*_{}[]()#!|':
        s = s.replace(c, '\\' + c)
    return s.replace('\r\n', '\n').replace('\n', '\n  ')


def render_markdown(b: ProjectBrief) -> str:
    lines = ['# BriefReady Project Brief', '', f'Project: {_safe(b.project_id)}', '',
             'This is a draft. Blocked items and unresolved decisions are not approved scope.', '',
             '## Original client request', '', _safe(b.original_prompt)]
    for status in ('confirmed', 'unclear', 'missing'):
        lines += ['', f'## {status.title()} requirements']
        items = [r for r in b.requirements if r.status == status]
        if not items:
            lines.append('- None')
        for r in items:
            lines.append(f'- **{_safe(r.id)}** — {_safe(r.description)} ({r.polarity}; {r.source})')
            if r.id in b.not_applicable_requirement_ids:
                lines.append('  - Not applicable under the selected parent answer (retained for history).')
            if r.original_evidence and r.original_evidence != r.evidence:
                lines.append(f'  - Original client quote: {_safe(r.original_evidence)}')
            if r.evidence is not None:
                lines.append(f'  - Evidence: {_safe(r.evidence)}')
            if r.decision_id:
                lines.append(f'  - Decision: {_safe(r.decision_id)}')
            lines.extend(f'  - Unresolved: {_safe(x)}' for x in r.unresolved)
    for title, items in [('Must implement', b.semantic_lock.must_implement),
                         ('Must not implement', b.semantic_lock.must_not_implement),
                         ('Requires approval', b.semantic_lock.requires_approval)]:
        lines += ['', f'## {title}'] + ([f'- {_safe(x)}' for x in items] or ['- None'])
    lines += ['', '## Dependencies']
    if b.dependencies:
        for d in b.dependencies:
            condition = f' — condition: {_safe(d.condition)}' if d.condition else ''
            lines.append(f'- {_safe(d.prerequisite_id)} → {_safe(d.dependent_id)} ({d.kind}){condition}')
        lines.append('- Only hard dependencies determine implementation order; conditional and unverified links require review.')
    else:
        lines.append('- No explicit dependencies were recorded.')
    if b.clarification_notes:
        lines += ['', '## Clarification coverage notes']
        lines.extend(f'- {_safe(note)}' for note in b.clarification_notes)
    lines += ['', '## Decision history']
    lines += [f'- {_safe(d.id)} / {_safe(d.question_id)}: {d.action} — {_safe(d.answer)}' for d in b.decisions] or ['- None']
    lines += ['', '## Open and deferred questions']
    for q in b.open_questions:
        lines.append(f'- {_safe(q.id)} ({q.status}, priority {q.priority:g}): {_safe(q.text)}')
        if q.why:
            lines.append(f'  - Why it matters: {_safe(q.why)}')
        lines.extend(f'  - {_safe(o.label)}' for o in q.options)
    if not b.open_questions:
        lines.append('- None')
    lines += ['', '## Deliverable checklist']
    for d in b.deliverables:
        lines.append(f'- [ ] {_safe(d.description)} — {d.status} ({_safe(", ".join(d.requirement_ids))})')
        lines.extend(f'  - {_safe(c)}' for c in d.acceptance_criteria)
    lines += ['', '## Implementation plan']
    lines.extend(f'{i}. {_safe(x)}' for i, x in enumerate(b.implementation_plan, 1))
    return '\n'.join(lines) + '\n'
