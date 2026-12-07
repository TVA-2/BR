# BriefReady integrated adaptive release (0.3.0)

Based on the supplied `BriefReady_Backend_Cleaned.zip`, not a new project skeleton. The original 78 collected regression cases remain. New additive fields were introduced in shared contracts with defaults for backward compatibility. Do not mix old and new module files individually: replace the source as a complete version after backup, and keep credentials separate.

## Verification in the packaging environment

- `python -m pytest -q -rs`: 95 passed, 2 skipped (97 collected). Both skipped tests require the unavailable `langgraph` package. The original 77 executable regression cases passed; the added suite exercised conditional branches, generic explicit approval, custom answers, defer/revisit, scenario safety, alternate follow-ups, ranking, ID collisions, adaptive context, core mode, static/API serving and persistent draft edits.
- `node --check frontend/app.js`: passed.
- Browser interaction smoke test: attempted, but Chromium navigation was blocked by environment policy (`ERR_BLOCKED_BY_ADMINISTRATOR`). HTTP API/static asset tests passed using FastAPI TestClient; actual local browser interaction must still be checked.
- Live Gemini requests not run: no API key in the package or testing environment. No claim that every model produces correct semantics or that real LangGraph execution has been tested for this release.

## Design choices

Explicit full/detail approval instead of allowing a new AI agent to decide scope silently; same-origin vanilla browser interface instead of introducing Next.js build dependencies; core/advanced workflow switch; separate saved Markdown draft rather than arbitrary editing of the approved structured registry. These choices preserve traceability and keep the local MVP easy to run.
