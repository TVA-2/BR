# BriefReady — Person 4: Orchestration, API and Persistence

## Responsibility
Person 4 connects the other engines, owns the workflow, project state, SQLite repository, FastAPI API and deterministic project brief.

## Workflow

For a new project:

`extract requirements → interpretations → scenarios → initial clarification questions → explicit conditional dependency mapping → rank all open questions → save state`

For a client answer:

`validate decision → generate adaptive clarification follow-ups when applicable → refresh interpretations/scenarios → refresh explicit dependencies → rank → save state`

The initial clarification set is not regenerated on every answer. Answered/deferred questions remain in history. A failed workflow turn is not saved.

## Engine integration

`backend/orchestration/graph.py` defines the `Engines` contract and LangGraph workflow. `live_engines()` imports Person 1 and Person 3 and uses `live_adapters.py` for Person 2's separate question models. Person 2's actual module exposes `generate_questions` and `generate_adaptive_questions`; it does not expose `map_dependencies` or `rank_questions`, so those two operations are supplied by explicit deterministic adapters. Only `depends_on` links from actual questions create conditional dependencies. No hard prerequisite is invented.

Person 3 owns decision validation and Semantic Lock. Person 4 never upgrades a requirement directly. The brief generator uses only supported confirmed scope; unresolved or blocked items remain visible.

## API

- `GET /health`
- `POST /projects`
- `GET /projects/{project_id}`
- `POST /projects/{project_id}/answers`
- `GET /projects/{project_id}/brief`
- `GET /projects/{project_id}/brief/markdown`

The API returns 422 for invalid input/decisions, 404 for missing projects, 409 for stale concurrent updates, and 503 for provider or unimplemented-module failures.

## Persistence

SQLite stores the complete validated `ProjectState` JSON and an optimistic version counter. A separate database is used for mock and live modes by default. Project state and decisions survive server restarts.

## Run and test

```powershell
python -m pip install -r requirements.txt
python -m pytest -q
$env:BRIEFREADY_MODE = "mock"
python -m uvicorn backend.main:app --reload
```

Open `http://127.0.0.1:8000/docs`. Mock mode accepts only the exact bakery fixture prompt and uses fixed data. Live mode requires `GEMINI_API_KEY` and `GEMINI_MODEL` in `.env` and never falls back to mock output.

`python -m scripts.run_part4 --reference` bypasses LangGraph for troubleshooting only. The default script and application use LangGraph.

## Limits

This is a local single-team MVP with no authentication or tenant isolation. Keep it bound to localhost. Conditional/unverified dependencies do not determine implementation order; only hard dependencies do. Decision reversal workflow, persistent user-edited brief versions, and public deployment are outside the current backend scope.
