# BriefReady — Part 1 implementation guide

This patch targets the original BriefReady_Backend_Starter.zip. It preserves `backend/shared/schemas.py` and the public signature `analyze_requirements(prompt: str) -> list[Requirement]`. Use only during the permitted build window and disclose AI-assisted code as required. Never copy over other members' work without checking with them.

## Setup (Windows PowerShell, project root)

1. Back up the existing Person 1 files. Extract this ZIP to a separate folder and copy its `backend/`, `scripts/`, and `tests/` contents into your existing BriefReady root, merging folders. Replace only the listed files. Do not replace the shared schemas, main.py, or any other engine. If you already wrote `llm_client.py`, compare it before replacing.
2. Ensure `google-genai` is installed in the shared virtual environment. Run `python -m pip show google-genai`; if absent, `python -m pip install google-genai`. Tell Person 4 to record the installed version in requirements.txt. Keep the working `.env` model and key; do not upload/share the key.
3. Run `python -m scripts.check_shared_llm` once to check live structured output.
4. Run `python -m pytest tests/test_requirement_engine.py tests/test_llm_client.py -v` for offline tests (15 tests). In the unchanged starter, adding `tests/test_contracts.py` gives 19 tests. Run from the project root with the venv activated.
5. Run `python -m scripts.run_part1` to test live extraction. Change PROMPT in scripts/run_part1.py to exercise a new client request. Keep API calls out of pytest discovery.

## Code walkthrough

- `backend/shared/llm_client.py`: shared generic Pydantic-returning Gemini adapter; loads local .env, 30-second per-request timeout, 2 SDK attempts, safe errors (including 503), no automatic mock fallback.
- `backend/requirement_engine/prompts.py`: extraction and confirmation critic instructions; client text is untrusted JSON-encoded data. Neutral descriptions and polarity avoid double negation.
- `backend/requirement_engine/validator.py`: pure deterministic exact quote, source and hedge checks; no mutation of input objects; missing decisions remain undecided; invalid source or evidence downgrades an item. This does NOT establish semantic correctness.
- `backend/requirement_engine/engine.py`: first structured LLM call extracts candidates. Python assigns local sequential IDs and validates them. A small baseline checklist for budget, timeline and definition of done catches absent extracted rows; these are candidates to verify, not proof of actual absence. A second structured LLM call critiques surviving confirmed items against the whole request. Missing or duplicate verdicts downgrade the requirement. Critic cannot upgrade or rewrite items. No valid confirmed candidates means no critic call. Provider failure raises an error instead of silently fabricating success.
- `tests/test_requirement_engine.py`: deterministic tests and mocked extraction/critic tests.
- `tests/test_llm_client.py`: fake-SDK tests of configuration, structured output and failures; do not exercise the real provider.
- `scripts/check_shared_llm.py`, `scripts/run_part1.py`: live manual tests, not collected by pytest.

## Handoff to Person 4

```python
from backend.requirement_engine.engine import analyze_requirements
requirements = analyze_requirements(raw_prompt)
# list[Requirement] -- not a dictionary or JSON string
```

Create ProjectState in orchestration. Do not rerun the initial extractor after each user answer or renumber IDs. Use the Decision Engine for human updates. LLMError must become an appropriate API error (e.g. 503 for a provider outage); empty input is a ValueError. The shared LLM client is synchronous: use normal synchronous FastAPI handlers or a thread pool for calls in async handlers.

## Acceptance checks

- Confirm browsing and ordering; flag optional payments, vague delivery area, vague design, and contradictory deadline.
- Explicit prohibition on mandatory accounts has status confirmed and polarity exclude. No Stripe or Google OAuth appears as confirmed unless explicitly authorized.
- Missing information has no quotation and cannot become approved. The original prompt remains unchanged.
- Exact quotations alone are not proof; the critic must assess semantic support. A second LLM can still make mistakes. Human review remains necessary. The hedge list is deliberately conservative; it can produce false positives. Prompt-injection resistance is not guaranteed.
- Offline tests verify code paths, not extraction accuracy of the live model. No real Gemini calls were made during author-side testing because the environment lacks the SDK and credentials.
