> **v0.5 optimized workflow:** Start with [START_HERE.md](START_HERE.md). It supersedes older setup instructions; existing core and advanced profiles are still supported.

# BriefReady — integrated adaptive MVP

BriefReady converts a client request into an evidence-linked project specification, asks clarification questions, explores alternative interpretations and edge-case business rules, records explicit human decisions, and generates an editable draft. The four original backend components and their public interfaces are retained. A lightweight same-origin HTML/CSS/JavaScript interface is included: no npm, separate frontend server, or frontend API key is required.

## Quick start (Windows / VS Code)

Extract the ZIP into a **new** folder and open the inner `BriefReady` directory (the one containing `backend`, `frontend`, `tests` and `requirements.txt`). Do not unzip into your old working project over team changes. Use your existing, working `.env` credentials if they are still private; do not copy a virtual environment to a different path. From the project root:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q -rs
```

If you already have a working virtual environment elsewhere, you may run its Python by absolute path instead of creating a new one. Python 3.11+ is required. The offline suite does not need a Gemini key.

### 1. Offline interactive demo (recommended first)

```powershell
$env:BRIEFREADY_MODE = "mock"
$env:BRIEFREADY_WORKFLOW = "optimized"
$env:BRIEFREADY_USE_LANGGRAPH = "true"
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000/**. Swagger is at `/docs`.

1. Click **Load demo request**, then **Analyze request**. The new bakery fixture has fulfilment, launch date, a parallel-reality card and an inventory scenario. The delivery-radius question starts inactive.
2. On the fulfilment question choose **Home delivery only**, leave **Automatically resolve direct field / scope answers** selected, and submit. The registry records the approved answer and the radius question activates. Try the same on a fresh demo project with **Pickup only** instead: the radius question stays inactive and its AI-suggested requirement is labelled not applicable.
3. Select **Owner approval** on Parallel Reality. Select **Resolve selected existing details only** and check **Order confirmation method**, then submit. A new question asks how long an order can remain pending. On a fresh project, selecting **Instant confirmation** produces a stock-availability follow-up instead.
4. Answer a scenario. It records the chosen business rule, not any proposed technical implications. Decide later on the launch date, then revisit it and submit a date. The original Launch date requirement should now become confirmed automatically, using the approved date as evidence.
5. Check the live registry, question history, Semantic Lock and deliverable checklist. Edit the Markdown draft, save it, copy or download it. Copy the project ID, reload the page, and load the project ID to verify persistence.

Mock mode accepts only the original starter bakery fixture and the new interactive bakery fixture. It is visibly marked as offline and uses fixture-backed generation, actual Python decision/condition logic, actual SQLite and API endpoints. It does **not** call Gemini or silently substitute mock data in live mode. The original fixtures and standalone scripts are retained.

If LangGraph cannot be installed, setting `$env:BRIEFREADY_USE_LANGGRAPH = "false"` uses the reference runner with the same workflow nodes for troubleshooting. This is **not** a LangGraph execution. Use `true` for your actual hackathon workflow.

### 2. Live mode

Stop the previous server with Ctrl+C. Copy `.env.example` to `.env` if you have no existing file, then enter your configured provider keys and model IDs. See START_HERE.md. Do not upload the file, expose the key to guests or paste it into the UI. The project does not hardcode any Gemini model name.

```powershell
$env:BRIEFREADY_MODE = "live"
$env:BRIEFREADY_WORKFLOW = "optimized"
$env:BRIEFREADY_USE_LANGGRAPH = "true"
.\.venv\Scripts\python.exe -m scripts.check_shared_llm
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Visit http://127.0.0.1:8000/ and paste a new request, e.g. a technical festival registration website, not just the bakery fixture. Each accepted answer triggers a workflow turn. Gemini proposes questions/interpretations/scenarios; Python validates and ranks them. An approved answer records the actual selected business rule. Direct field/scope answers automatically resolve their original requirement where supported; explicitly select full or detail resolution for other answers. Model output is probabilistic; it may choose not to generate an interpretation/scenario when no useful one exists. In optimized mode, successfully extracted and verified requirements and approved answers are saved even if subsequent question generation fails. Retry pending questions from the workspace. Initial extraction or evidence critic failure still requires retrying the input. The legacy advanced and core profiles retain their original failure behaviour.

Set `$env:BRIEFREADY_WORKFLOW = "core"` and restart to skip generation of interpretation and scenario cards for new projects and reduce API calls. Existing saved project questions are preserved. The core path still performs extraction, evidence, clarification, adaptive ranking and brief generation. Live and mock databases are separate; the profile is configured at server startup.

## What changed in this release

- `backend/shared/conditions.py`: safe, deterministic conditional-question language. A condition is a string containing a JSON array of exact parent option IDs, e.g. `'["delivery","both"]'`. Boolean parents use `"true"` or `"false"`. A single exact option ID is also accepted. The answer must be an approved substantive answer. Unknown parents, invalid prose, circular links, unapproved parents and mismatched values fail closed. Inactive questions remain in history. A missing candidate that is only relevant under explicitly false branches is labelled not applicable, not silently marked excluded.
- `orchestration/state.py`: preserves question history, evaluates conditions, makes resolved or excluded questions inactive, remaps same-batch ID collisions. `live_adapters.py` recalculates `(D+1) * impact * risk / effort`, with D the number of distinct reachable unresolved requirement IDs in recorded dependency links. The scores are a heuristic, not a proof of optimality. No invented hard implementation prerequisites.
- `clarification_engine`: initial questions include unresolved details of confirmed requirements in integrated mode; adaptive generation sees all previous questions and approved answers (including interpretation and scenario choices). The adapter filters excluded / not-applicable requirements and offers review questions for uncovered gaps. Conditions must use exact IDs. AI suggestions do not modify approved requirements.
- `decision_engine/approvals.py`: validated custom `other:<text>` answers when allowed; deferred questions can be answered later; explicit generic whole-requirement or detail-only resolution with evidence preservation, typed values and conflict checks. Resolving a hypothetical scenario does not authorize entire feature scope. Direct scope/date rules from the starter remain supported, with broader launch-date wording and standalone field resolution. Original evidence is retained and the existing requirement ID is reused. Unrelated unresolved details remain pending. Generic or ambiguous resolutions still use an explicit human control rather than a new LLM that could incorrectly approve scope.
- `semantic_lock.py` and `brief_generator.py`: respect explicit resolutions and conditional applicability. Preserve original evidence and decision IDs. Proposals remain distinct from approved decisions.
- `graph.py`: optimized, advanced and core profiles. Accepted interpretation and scenario answers can trigger adaptive follow-ups. Rejected and deferred answers are recorded; deferred answers remain revisitable. Prioritization and conditions refresh each turn.
- `frontend/`: browser UI served by FastAPI, using the actual endpoints; no hardcoded live requirement data. The two demo prompt fixtures are intentionally separate from live generation.
- `PUT /projects/{project_id}/brief/edit`: revision-checked editable Markdown draft persisted in SQLite, separate from generated scope. A new decision may make a saved edit stale; it is preserved and can be loaded to reconcile, while export defaults to the current generated draft. Text edits do not approve scope or modify the structured requirement registry.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/` | Interactive browser workspace |
| GET | `/health` | Liveness and configured live/mock mode |
| POST | `/projects` | Create project from `{"prompt":"..."}` |
| GET | `/projects/{project_id}` | Saved state |
| POST | `/projects/{project_id}/answers` | Record a typed decision |
| GET | `/projects/{project_id}/brief` | Structured brief + generated and saved draft |
| PUT | `/projects/{project_id}/brief/edit` | Save `{"markdown":"...","revision":"<draft_revision>"}` (null resets to generated text) |
| GET | `/projects/{project_id}/brief/markdown` | Download current saved edit (if current) or generated Markdown |

### Explicit decision resolution example

Use actual IDs and options returned by the project. This mock example records a **whole-field** answer, explicitly confirmed by the human:

```json
{
  "id":"DEC-001",
  "question_id":"Q-DELIVERY",
  "answer":"delivery",
  "action":"approve",
  "requirement_ids":["R-DELIVERY"],
  "resolution":{"requirement_id":"R-DELIVERY","mode":"full","polarity":"include","details":[]}
}
```

For a partial answer about one of the requirement's existing unresolved details:

```json
{
  "id":"DEC-002",
  "question_id":"Q-REALITY",
  "answer":"manual",
  "action":"approve",
  "requirement_ids":["R-ORDER"],
  "resolution":{"requirement_id":"R-ORDER","mode":"detail","details":["Order confirmation method"]}
}
```

Omit `resolution` (and leave `record_only` false) for automatic direct scope or field resolution. Set `record_only: true` to keep the answer as a separate rule without automatic scope/field resolution. Explicit full or detail resolution remains available. Ambiguous or compound answers are not presumed to settle an entire requirement. Grouped questions record the selected rule, not automatic approvals of all linked requirements. `action: defer` takes null; `action: reject` takes null and does not automatically exclude a feature except on an explicit scope question. Choice answers use option IDs, multi-choice answers use an array, custom answers use `other:Your text` only when `allow_other` is true. Previously answered decisions are not automatically reversible; this preserves traceability. If an earlier answer is recorded but its single linked requirement is still unresolved, expand **Inactive questions & decision history** and use **Confirm linked requirement** (or **Confirm exclusion** if appropriate). This resubmits the same answer with explicit full resolution and a new decision ID, preserving the earlier decision. The backend rejects attempts to change the earlier answer using this path. Use a new decision ID for each new answer. Inactive questions cannot be answered. API errors return 422, 404, 409, or 503 as appropriate.

## Testing and limitations

- `python -m pytest -q -rs` runs all original regression tests plus new adaptive workflow tests. The two LangGraph tests require the actual installed package. See `RELEASE_NOTES.md` for the exact results in the packaging environment.
- `node --check frontend/app.js` optionally checks JS syntax if Node is installed; Node is not needed to run the app.
- Existing four-person READMEs and backend completion notes describe the earlier implementation; this README supersedes their run instructions.
- Gemini live semantic quality, actual LangGraph execution in the final version, and full browser interaction still need local verification. Models may propose imperfect conditions, questions or implications; validation and explicit user decisions reduce but do not eliminate errors. The condition language is deliberately small (OR over one parent's answer IDs, with chained parents); arbitrary natural-language conditions are not executable. Custom answers may need follow-up before a branch can be selected. There is no unrestricted automated reversal of confirmed decisions, authentication, multi-tenant isolation or public deployment. Keep the service on loopback. Do not use private real client information in demos.
- Store `.env`, `.venv`, and local SQLite files outside source ZIPs or exclude them. Existing `.env` and databases are not included. For event submission, follow your hackathon's build-window and AI-assistance disclosure rules.
