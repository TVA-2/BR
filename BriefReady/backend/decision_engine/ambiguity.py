"""Generate alternatives and scenario cards using the existing Question schema."""
import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field
from backend.shared.schemas import ProjectState, Question, Option
from backend.shared.llm_client import generate_structured
from .prompts import INTERPRETATION_PROMPT, SCENARIO_PROMPT


class DraftOption(BaseModel):
    label: str
    implications: list[str] = Field(default_factory=list)


class DraftQuestion(BaseModel):
    requirement_id: str
    text: str
    options: list[DraftOption]
    why: str = ""
    resolution_hint: Literal["scope", "field", "detail", "rule"] = "rule"
    impact: int = Field(default=3, ge=1, le=5)
    risk: int = Field(default=3, ge=1, le=5)
    effort: int = Field(default=2, ge=1, le=5)


class DraftResult(BaseModel):
    questions: list[DraftQuestion]


def normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:16]
    return f"{prefix}-{digest}"


def eligible_ids(state: ProjectState, kind: Literal['interpretation', 'scenario']) -> set[str]:
    # One card of each kind per requirement for the MVP. Part 2 owns follow-ups.
    already_covered = {rid for q in state.questions if q.kind == kind for rid in q.requirement_ids}
    return {
        r.id for r in state.requirements
        if r.id not in already_covered
        and r.polarity != 'exclude'
        and r.source != 'ai_suggestion'
        and (r.status == 'unclear' or (r.status == 'confirmed' and (kind == 'scenario' or r.unresolved)))
    }


def generate_cards(state: ProjectState, kind: Literal['interpretation', 'scenario']) -> list[Question]:
    eligible = eligible_ids(state, kind)
    if not eligible:
        return []
    prompt = INTERPRETATION_PROMPT if kind == 'interpretation' else SCENARIO_PROMPT
    data = {"eligible_requirement_ids": sorted(eligible), "project": state.model_dump(mode='json', exclude={"edited_markdown", "edited_markdown_base", "intelligence_warning", "pending_adaptive_ids", "clarification_notes"})}
    result = generate_structured(prompt + '\nPROJECT DATA (JSON):\n' + json.dumps(data, ensure_ascii=False), DraftResult)
    return validate_cards(state, kind, result)


def validate_cards(state: ProjectState, kind: Literal['interpretation', 'scenario'], result: DraftResult) -> list[Question]:
    eligible = eligible_ids(state, kind)
    existing_texts = {normalize(q.text) for q in state.questions}
    existing_ids = {q.id for q in state.questions}
    cards = []
    for draft in result.questions:
        if len(cards) >= 3:
            break
        text = draft.text.strip()
        if draft.requirement_id not in eligible or not text or normalize(text) in existing_texts:
            continue
        options = []
        seen = set()
        for option in draft.options:
            label = option.label.strip()
            key = normalize(label).rstrip('.!?')
            if not key or key in seen or key in {'defer', 'not decided yet', 'undecided', 'not sure', 'decide later'}:
                continue
            seen.add(key)
            options.append(Option(id=stable_id('OPT', key), label=label, implications=option.implications))
        if not 2 <= len(options) <= 4:
            continue
        qid = stable_id('INT' if kind == 'interpretation' else 'SCN', draft.requirement_id, normalize(text))
        if qid in existing_ids:
            continue
        options.append(Option(id='defer', label='Not decided yet'))
        cards.append(Question(id=qid, requirement_ids=[draft.requirement_id], text=text, kind=kind,
                              answer_type='choice', options=options, why=draft.why,
                              impact=draft.impact, risk=draft.risk, effort=draft.effort,
                              resolution_hint=draft.resolution_hint if kind == "interpretation" else "rule"))
        eligible.remove(draft.requirement_id)
        existing_texts.add(normalize(text))
        existing_ids.add(qid)
    return cards


def generate_interpretations(state: ProjectState) -> list[Question]:
    return generate_cards(state, 'interpretation')
