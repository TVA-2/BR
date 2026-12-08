# BriefReady — Person 3 implementation

## 1. Merge, do not nest
Extract into a temporary folder; copy the contents into the host's existing BriefReady root. Replace only the decision engine placeholder and add these files. Keep the shared contracts coordinated: do not independently replace `backend/shared/schemas.py`, Person 1's client, other engines, or local environment files. The integrated contract now also supports multi-choice answers and conditional question metadata. Person 1's shared `backend/shared/llm_client.py` is required. The shared client imports the Gemini SDK lazily; tests mock its function and do not call Gemini. Run from the project root with the activated virtual environment, or replace `python` with `.\.venv\Scripts\python.exe`. Do not expose credentials via Live Share.

## 2. Files and responsibilities
- `prompts.py`: separate interpretation and scenario prompts.
- `ambiguity.py`: candidate response schema, generation, validation, stable question and option IDs. Uses the existing `Question` / `Option` types. Returns only new cards, max three per call and one card per requirement per kind. Excluded features and ungrounded AI suggestions are not candidate targets. Existing questions prevent repeated generation for that kind/requirement. Options include `defer`; implications are suggestions only.
- `scenarios.py`: scenario entry point, uses the shared card generator.
- `approvals.py`: validate decision IDs, question/target IDs, typed answers and open status; create a deep-copied updated state; record decision; explicit direct scope mapping; reject contradictions on direct scope, stale answers and reused IDs. No Gemini call for approval.
- `semantic_lock.py`: derives must implement, must not implement, requires approval from evidence and recorded decisions; protects optional parent scope.
- `engine.py`: four public functions from original starter.
- `tests/test_decisions.py`: offline unit tests with original mock files.
- `scripts/run_part3.py`: offline walkthrough, optional live generation.

## 3. Commands
```
python -m pytest tests/test_decisions.py -v
python -m scripts.run_part3
python -m scripts.run_part3 --live
```
The first two commands need no Gemini request. The third requires Person 1's working shared client, SDK, .env and network. It may produce different cards on every run or none when there is nothing useful to ask. It never silently substitutes mocks after an API failure.

## 4. Public contracts (unchanged)
```
from backend.decision_engine.engine import (
    generate_interpretations, generate_scenarios, process_decision, get_semantic_lock,
)
# state: ProjectState
state.questions.extend(generate_interpretations(state))
state.questions.extend(generate_scenarios(state))
# Save these actual question records before accepting an answer.
# decision: Decision
state = process_decision(state, decision)
lock = get_semantic_lock(state)
```
Person 4 owns persistence, IDs for user decisions, API, merging and the feedback loop. Person 2 owns ranking, applicability/filtering and follow-up questions. Person 3 does not mutate the input state, run a server or modify shared schemas. Use the returned state. Generation returns new questions only; retain existing records including answered/deferred ones. Merge by question ID; do not overwrite past options or delete answered questions. Person 2 should not repeat an answered question. Excluded feature questions should be marked inactive, not erased. When editing a previously answered decision, the MVP rejects silent reversals; explicit revision workflow is outside this module. Invalid decisions raise ValueError; map to a suitable 4xx in API. Handle shared LLM errors separately, without claiming success.

## 5. Decision semantics
Choice answers use option IDs, not option text; multi-choice answers use a unique list of option IDs; date YYYY-MM-DD; numbers finite, booleans true/false, text nonblank. `approve` confirms the selected answer, not all implications. `defer` leaves unresolved; `approve` + defer option normalizes to defer. `reject` with null answer rejects the offered question/proposal, not necessarily the entire feature. A direct scope question such as `Should we include Online payments?` can explicitly exclude the feature via rejection or No. The mock payment choices map store-only to exclusion, online/both to inclusion. For generic options, `Include: <exact requirement description>` and `Exclude: <exact requirement description>` are supported explicit scope statements. Narrow field questions such as `What is the launch deadline?` can resolve the matching missing field. A generic answer produces a new confirmed rule linked to the decision, rather than upgrading the parent automatically; the parent remains unresolved unless clearly resolved. The mock confirmation question clears its named subdetail. Conditional rules remain in requires_approval until their parent scope is confirmed and included. No separate schema for conditional business rules is added. For text/free-form revisions or semantic conflicts across different questions, use human review; no claim of full natural-language contradiction detection. Original prompt is immutable; when a target is confirmed by a decision, its evidence is the selected label or explicit rejection and decision_id links to the history. The current schema stores one current evidence field per requirement, not a full provenance audit trail.

## 6. Bakery demo
Original mock has Q-001 payment, Q-002 launch date, Q-003 order confirmation. Choose `store` on Q-001 -> REQ-002 confirmed/exclude, linked DEC-001. Choose `manual` on Q-003 -> approved owner-approval rule, original ordering remains confirmed. Launch date stays missing until answered. No login requirement is introduced; mandatory customer account creation remains excluded. `get_semantic_lock` returns a Pydantic object. Do not treat must_implement as an authorization for a suggested option implication; it only lists current supported scope and approved active rules. The final brief generator should still mark remaining subdetails unresolved.

## 7. Limitations and event rules
LLM card relevance and semantic interpretation are imperfect; exact IDs and valid schemas do not establish factual or semantic correctness. Direct decision resolution uses deliberately conservative mappings, including fixture-specific mappings; new domains may require additional explicit rules or human review. The module cannot stop an external AI builder from ignoring constraints. No Blast Radius, dynamic graph, Compliance Auditor or frontend. Use only within the permitted build window, and disclose significant AI assistance and reused code per the official rules. Tests are offline with mock LLM output; live provider behavior has not been verified here.
