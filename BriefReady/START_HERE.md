# BriefReady v0.5 — optimized adaptive MVP

This full project supersedes v0.4.1. Back up your working folder; extract this ZIP into a new folder. Any edits made locally after the v0.4.1 ZIP (except the reported test fixture fix, included here) need to be reconciled separately. Copy your private `.env` only if safe. Copy project `data/` only while the old server is stopped if you need old projects. Do not copy a virtual environment. Python 3.11+ required.

## Start on Windows

Open the inner BriefReady folder in VS Code. Run these PowerShell commands:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
code .env
```

Edit the existing settings in `.env`, do not append duplicate entries:

```dotenv
BRIEFREADY_MODE=live
BRIEFREADY_WORKFLOW=optimized
BRIEFREADY_USE_LANGGRAPH=true
BRIEFREADY_LLM_PROVIDERS=groq,gemini
BRIEFREADY_LLM_CACHE=true
GROQ_API_KEY=your_existing_groq_key
GROQ_MODEL=openai/gpt-oss-20b
GEMINI_API_KEY=your_existing_gemini_key
GEMINI_MODEL=your_existing_model
```

If your terminal previously set `$env:BRIEFREADY_WORKFLOW = "core"`, it overrides the file. Open a fresh terminal or explicitly set `$env:BRIEFREADY_WORKFLOW = "optimized"`. Also check the mode and provider order if they were previously overridden. Never put real credentials in the example, public repo, or JavaScript.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs
.\.venv\Scripts\python.exe -m scripts.check_shared_llm
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ (not the HTML file directly), then Ctrl+F5. The smoke test bypasses the cache so it tests an actual provider. If the smoke test fails, it does not mean the offline tests failed: verify cloud quota and configuration separately. Do not repeatedly restart the server to bypass cooldowns.

## What optimized mode does

- Initial extraction (one logical request), evidence critic (one if there are confirmed candidates), combined question generation (one if there are relevant targets). Up to three initial logical LLM calls instead of five; provider failover may make additional attempts. Clarification, interpretations, and scenario suggestions are validated with the existing engine validators. The model may return no useful cards. Generation is capped at 6 clarification questions, 2 interpretations and 2 scenarios, plus deterministic review prompts for uncovered gaps.
- On answer: the existing deterministic decision engine updates the requirement registry, then the adaptive engine may generate one batch of follow-ups; the original analysis and separate interpretation/scenario generation are not repeated. Dependency filtering and ranking are deterministic. The previous launch-date, deferral, custom answer and explicit resolution fixes are retained.
- If combined generation fails, the saved verified registry and deterministic review questions are returned and the page shows **Retry pending AI questions**. If adaptive generation fails, the accepted decision is saved and the same retry control resumes pending generation without reapplying the decision. This is partial recovery, not full crash-proof checkpointing: extraction and critic must succeed before a project can be created. Exact successful responses can be reused when resubmitting the same prompt if caching is enabled.
- Click **Explore alternative realities** or **Explore edge cases** beside an eligible requirement for one focused AI call. Already-generated cards are reused; no rerun is needed. These buttons also work in core mode. An optional exploration error does not erase the existing project. They may not appear for confirmed requirements without ambiguity or for excluded or missing-only requirements.
- Exact validated AI responses can be cached locally for up to 24 hours (up to 500 rows), keyed by prompt, schema and model configuration. Cache hits do not call a provider. Cached results can contain private client data. Set `BRIEFREADY_LLM_CACHE=false` for sensitive projects; stop the server and delete `data/llm_cache.sqlite3` to clear existing cached responses. Expired entries are ignored and removed on subsequent writes. Cache is not used as fake generation for new prompts.
- Stage-specific completion budgets for Groq/OpenRouter (512 smoke, 3072 extraction, 1536 critic, 4096 combined, 2048 adaptive). `BRIEFREADY_MAX_COMPLETION_TOKENS` optionally overrides all cloud HTTP completion caps. Small caps can truncate long answers; larger caps consume more quota. The Gemini SDK and Ollama retain previous generation settings. Provider-supplied numeric Retry-After is respected where available; otherwise default cooldown applies. No free API can guarantee availability.

## Optional OpenRouter or Ollama

OpenRouter is supported but NOT required. Get a key at https://openrouter.ai/settings/keys and choose an exact model ID with structured-output support from https://openrouter.ai/models?fmt=cards&supported_parameters=structured_outputs . Free models still have limits; paid models can incur charges. If desired, add these settings:

```dotenv
BRIEFREADY_LLM_PROVIDERS=groq,gemini,openrouter
OPENROUTER_API_KEY=your_key
OPENROUTER_MODEL=your_chosen_model_id
OPENROUTER_FALLBACK_MODELS=
```

Optional comma-separated fallback model IDs must also support structured outputs. OpenRouter request uses its documented `models` array for fallback and `provider.require_parameters=true` for compatible endpoints. Docs: https://openrouter.ai/docs/guides/routing/model-fallbacks and https://openrouter.ai/docs/guides/features/structured-outputs . Test your actual chosen models before evaluation. For a provider-specific smoke test temporarily set `$env:BRIEFREADY_LLM_PROVIDERS = "openrouter"`, run the smoke command, then remove the override with `Remove-Item Env:BRIEFREADY_LLM_PROVIDERS`.

Ollama remains optional, for a machine with a downloaded model. Use `BRIEFREADY_LLM_PROVIDERS=ollama` for a local-only test, or append it to the configured cloud list. See PROVIDER_SETUP.md. Judges can run the whole application locally with approved private evaluation credentials or their own keys. This is a local MVP, not a hosted credential gateway. Do not commit provider keys, SQLite, or the cache. No authentication or multi-user deployment security is included.

## Test without API calls

```powershell
$env:BRIEFREADY_MODE = "mock"
$env:BRIEFREADY_WORKFLOW = "optimized"
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Load the built-in demo request, analyze, choose Pickup or Delivery and choose an interpretation. The fixture is clearly marked mock; it is not live AI. Test deferring then answering a date. Stop the server, remove the mode override (`Remove-Item Env:BRIEFREADY_MODE`) and start again for live testing.

## Live acceptance checks

Try a short unfamiliar request: “Build an event registration site. Some events might be paid. Coordinators need access. Students must not be forced to create accounts. Our launch date isn't finalized.”

1. Confirm evidence and question types. Check alternatives and edge cases, or use the exploration buttons if needed.
2. Choose a parallel reality and inspect the relevant follow-up questions.
3. Defer the date question, then answer it: the same requirement should become confirmed with approved evidence.
4. Verify the brief and edit/save it. If AI fails after extraction or answering, verify the saved state and retry button rather than starting another project.

## New/changed source paths

- `backend/orchestration/combined.py`: combined structured generation, reuse of all question validators.
- `backend/orchestration/graph.py`, `engine.py`, `state.py`: optimized routing, pending generation, on-demand exploration and saved state.
- `backend/shared/llm_client.py`, `response_cache.py`: provider routing, OpenRouter, completion budgets and persistent optional exact-response cache.
- `backend/shared/schemas.py`, `backend/main.py`: backward-compatible optional recovery fields and two new endpoints.
- `backend/clarification_engine/engine.py`, `backend/decision_engine/ambiguity.py`: reusable output validators.
- `frontend/index.html`, `frontend/app.js`: retry controls, focused exploration and recovery status.
- `tests/conftest.py`, `test_llm_client.py`: isolate tests from real credentials and cache.
- `tests/test_optimized_workflow.py`, `test_optimized_gateway.py`: new regression tests.

## Verification and limits

Offline test run in authoring environment: 129 passed, 3 skipped (LangGraph not installed). Expect 132 passing if the three local LangGraph tests pass. Python compilation and JavaScript syntax checks passed. Mocked transport tests verify the call shape and failover but no real provider inference, browser automation or LangGraph execution was possible here. Actual response relevance, latency, model schema support and quota need live validation. New files are built from the supplied v0.4.1 ZIP, not any later local edits. Use the code within the event's permitted build window and disclose significant AI assistance as required.
