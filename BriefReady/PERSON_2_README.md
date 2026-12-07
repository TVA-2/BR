# BriefReady — Person 2: Clarification Intelligence

## Responsibility
Person 2 owns initial clarification questions and adaptive follow-ups. It filters to unclear/missing requirements, groups compatible gaps, prioritizes questions, and validates question references. It does not approve requirements or change requirement status; Person 3 owns decisions.

## Public module API

```python
from backend.clarification_engine.engine import (
    generate_questions,
    generate_adaptive_questions,
)

initial = generate_questions(original_prompt, requirements)
adaptive = generate_adaptive_questions(
    original_prompt,
    requirements,
    previous_questions=initial.questions,
    answers=answers,
)
```

The module uses `RequirementInput`, `ClarificationQuestion`, `QuestionSet`, `Answer`, and `AdaptiveQuestionSet` from `models.py`.

## Integration adapter

The API and Person 3 use the shared models in `backend/shared/schemas.py`. `backend/orchestration/live_adapters.py` converts Person 2 questions to/from those shared contracts. It preserves answer types, option IDs, `required`, `allow_other`, `depends_on`, `show_if`, rationale, and priority. Single-choice, multi-choice, text, and yes/no controls are supported. A “not sure yet” option is normalized to the shared `defer` option.

Person 2's module does not expose `map_dependencies` or `rank_questions`. Person 4 supplies deterministic adapters: explicit `depends_on` question links become conditional requirement dependencies, and all open questions are ranked from the Person 2 priority value plus shared impact/risk/effort. No hard dependency is inferred from related wording.

Initial questions are generated once for a new project. After an approved answer to a clarification question, the orchestrator calls `generate_adaptive_questions`; it does not regenerate the entire initial question set on every turn.

## Validation

```powershell
python -m pytest tests/test_clarification_engine.py -v
python -m pytest tests/test_live_integration.py -v
```

The nine standalone Person 2 tests mock `generate_structured` and require no Gemini key. The live integration tests also mock the LLM response but run the actual Person 1, Person 2, Person 3, and Person 4 code together.

## Limits

The minimum-question strategy is a practical heuristic, not a mathematical guarantee. Generated questions may still need human editing. An answer to a sub-detail does not automatically approve the parent feature. The adaptive engine proposes follow-ups; Person 3 validates decisions and updates project state.
