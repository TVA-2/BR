# BriefReady integrated adaptive release (0.3.0)

Based on the supplied `BriefReady_Backend_Cleaned.zip`, not a new project skeleton. The original 78 collected regression cases remain. New additive fields were introduced in shared contracts with defaults for backward compatibility. Do not mix old and new module files individually: replace the source as a complete version after backup, and keep credentials separate.

## Verification in the packaging environment

- `python -m pytest -q -rs`: 95 passed, 2 skipped (97 collected). Both skipped tests require the unavailable `langgraph` package. The original 77 executable regression cases passed; the added suite exercised conditional branches, generic explicit approval, custom answers, defer/revisit, scenario safety, alternate follow-ups, ranking, ID collisions, adaptive context, core mode, static/API serving and persistent draft edits.
- `node --check frontend/app.js`: passed.
- Browser interaction smoke test: attempted, but Chromium navigation was blocked by environment policy (`ERR_BLOCKED_BY_ADMINISTRATOR`). HTTP API/static asset tests passed using FastAPI TestClient; actual local browser interaction must still be checked.
- Live Gemini requests not run: no API key in the package or testing environment. No claim that every model produces correct semantics or that real LangGraph execution has been tested for this release.

## Design choices

Explicit full/detail approval instead of allowing a new AI agent to decide scope silently; same-origin vanilla browser interface instead of introducing Next.js build dependencies; core/advanced workflow switch; separate saved Markdown draft rather than arbitrary editing of the approved structured registry. These choices preserve traceability and keep the local MVP easy to run.

## v0.4 — provider resilience
- Updated `backend/shared/llm_client.py`, `backend/main.py`, `frontend/app.js`, `scripts/check_shared_llm.py`, `.env.example`.
- Added `tests/test_provider_failover.py` and `PROVIDER_SETUP.md`.
- Preserved the original API contracts and all agent modules. `BRIEFREADY_LLM_PROVIDERS` is opt-in for existing .env files.
- All provider calls use Pydantic output validation. No silent mock fallback.

## v0.4.1 — requirement registry resolution and defer/revisit fix

- Preserved the v0.4 Groq/Gemini/Ollama gateway, rate-limit failover, cooldowns and provider indicator.
- Direct answers to standalone date fields now recognize normal paraphrases (e.g. “What is your preferred launch date?”), instead of requiring an exact match to “What is the launch date?”. A valid answer after a defer updates the same requirement ID and records the date, source, original quote and decision ID. Other standalone fields and unambiguous direct scope questions also resolve automatically where supported. Matching uncertainty details are removed; unrelated details are retained.
- The frontend defaults to automatic direct-field/scope resolution for ordinary clarification questions. `record_only: true` is an explicit opt-out. Full and detail-only human resolution remain available. Hypothetical scenarios, compound/ambiguous answers and uncertain scope are not automatically approved.
- Previously recorded answers: expand Inactive questions & decision history and select Confirm linked requirement or Confirm exclusion only if the saved answer genuinely resolves the entire single linked requirement. The backend verifies that the answer is unchanged, records a new decision, and removes the redundant derived row only if no other questions, decisions or dependencies refer to it. Prior decision history is retained. This is not unrestricted editing of approved decisions; old stored projects are not silently migrated.
- New `tests/test_registry_resolution.py` exercises paraphrased dates, deferred date and choice answers through FastAPI, SQLite reload, brief and Semantic Lock updates, field uncertainty, preservation of unrelated details, record-only, explicit review, and protection against over-confirmation.
- Final run: 119 passed, 2 skipped (121 collected). The two skipped tests require LangGraph, which is not installed in the packaging environment. Provider failover tests use simulated responses; actual cloud/local inference and full browser interaction need local verification. `node --check frontend/app.js` passed. No credentials or databases are packaged.
- The existing workflow still commits a turn only when the complete workflow succeeds. If all live providers fail during adaptive generation, retry the answer when a provider is available. No stage-level checkpointing is added in this patch.
