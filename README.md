# BriefReady

**BriefReady** is a human-in-the-loop requirement clarification, decision validation, and project brief generation workspace. It transforms ambiguous, hedged, or incomplete client project prompts into a traceable, scope-locked **Project Brief** backed by deterministic evidence validation and a live **Semantic Lock**.

---

## 1. Core Product Principles & Invariants

BriefReady is built around strict engineering guardrails so AI assistance accelerates scoping without inventing requirements or silently overriding client intent:

1. **Evidence-Grounded Extraction (No Silent Hallucination):**
   - Every confirmed requirement extracted from a client prompt must be backed by an exact verbatim substring from the immutable original prompt, verified deterministically (`validator.py`) and reviewed by a second-pass semantic critic.
   - Missing baseline items (budget, launch timeline, definition of done) have no quotation and cannot be marked `confirmed` or `approved` without an explicit client decision.
2. **Human-in-the-Loop Decision Authority & Semantic Lock:**
   - AI proposes clarification questions, interpretations, and scenarios—it never approves scope on its own.
   - Only validated client `Decision` records (`approve`, `reject`, `defer`) update project state, continuously computing three Semantic Lock boundaries:
     - **Must Implement:** Confirmed inclusions and approved active rules.
     - **Must Not Implement:** Confirmed exclusions and explicit scope rejections.
     - **Requires Approval:** Unclear, missing, deferred, or parent-dependent conditional items.
3. **Minimum-Question & Adaptive Clarification Strategy:**
   - Clarifications target only unclear or missing gaps, group compatible gaps, and rank open questions by priority, impact, risk, and effort.
   - The initial question set is generated once per project; subsequent answer turns trigger **adaptive follow-up generation** rather than regenerating the entire initial set.
4. **Explicit Conditional Dependencies Only:**
   - Only explicit `depends_on` question links map to conditional dependencies. No hard implementation prerequisites are inferred from vague wording.
5. **Fail-Loud Provider Policy (Zero Silent Mock Fallback):**
   - In `live` mode, provider outages or validation errors surface explicitly (`LLMError` → HTTP `503`) rather than silently substituting mock data. `mock` mode is strictly isolated to the fixed bakery demonstration prompt.

---

## 2. System Architecture & Workflow

BriefReady combines a modular four-engine Python backend (orchestrated with **LangGraph**, served via **FastAPI**, and persisted in **SQLite**) with a zero-build monochrome two-pane frontend (`index.html`).

### End-to-End State Transitions

* **New Project (`POST /projects`):**
  ```text
  raw client prompt
    → [Engine 1] Extract & validate grounded requirements (+ critic pass)
    → [Engine 3] Generate interpretation & scenario cards
    → [Engine 2] Generate initial ranked clarification questions
    → [Adapters] Map explicit `depends_on` links & rank open questions
    → [Engine 4] Persist initial ProjectState (SQLite + optimistic version)
  ```

* **Client Answer Turn (`POST /projects/{project_id}/answers`):**
  ```text
  submitted Decision (approve / reject / defer)
    → [Engine 3] Validate IDs, typed answer & open status; update state & Semantic Lock
    → [Engine 2] Generate adaptive follow-up questions (when applicable)
    → [Engine 3] Refresh interpretations & scenarios (preserving history)
    → [Adapters] Refresh explicit conditional dependencies & re-rank open questions
    → [Engine 4] Persist updated ProjectState
  ```

### Repository Structure

```text
├── index.html                           # Zero-build monochrome two-pane frontend (Light/Dark)
├── requirements.txt                     # Python runtime & test dependencies
├── .env.example                         # Environment template (copy to local .env)
├── .gitignore                           # Excludes .env, SQLite DBs, caches, and .venv
├── .vsls.json                           # Live Share exclusions for secrets & local DBs
├── backend/
│   ├── main.py                          # FastAPI application & HTTP endpoints
│   ├── shared/
│   │   ├── schemas.py                   # Shared Pydantic contracts (ProjectState, Requirement, Question, Decision)
│   │   └── llm_client.py                # Shared structured-output LLM gateway, failover & SQLite cache
│   ├── requirement_engine/              # [Engine 1] Prompt extraction, deterministic quote/hedge checks & critic
│   │   ├── engine.py                    # Public API: analyze_requirements(prompt)
│   │   ├── prompts.py                   # Untrusted-input extraction & confirmation critic prompts
│   │   └── validator.py                 # Pure deterministic quote, source & hedge validator
│   ├── clarification_engine/            # [Engine 2] Initial & adaptive clarification intelligence
│   │   ├── engine.py                    # Public API: generate_questions(), generate_adaptive_questions()
│   │   └── models.py                    # Standalone clarification question & answer models
│   ├── decision_engine/                 # [Engine 3] Ambiguity/scenarios, decision validation & Semantic Lock
│   │   ├── engine.py                    # Public API: generate_interpretations(), generate_scenarios(), process_decision(), get_semantic_lock()
│   │   ├── ambiguity.py                 # Candidate card generation & validation (max 3/call, defer support)
│   │   ├── scenarios.py                 # Scenario card entry point
│   │   ├── approvals.py                 # Pure state-copy decision validation & direct scope mapping
│   │   └── semantic_lock.py             # Derives must_implement, must_not_implement, requires_approval
│   └── orchestration/                   # [Engine 4] LangGraph workflow, adapters, persistence & brief builder
│       ├── graph.py                     # LangGraph workflow & Engines contract
│       └── live_adapters.py             # Bridges Engine 2 models to shared contracts; dependency & ranking adapters
├── scripts/                             # Manual smoke-check & walkthrough runners
└── tests/                               # Offline deterministic & mocked-LLM pytest suite
```

---

## 3. Engine Contracts & Responsibilities

### Engine 1: Requirement Extraction (`backend/requirement_engine/`)
* **Public Entrypoint:** `analyze_requirements(prompt: str) -> list[Requirement]`
* **Behavior:**
  1. Treats client text as untrusted JSON-encoded data and extracts candidate requirements via structured LLM output.
  2. Assigns local sequential IDs (`REQ-001`, …) and runs pure deterministic checks (`validator.py`) for exact prompt quotes, valid sources, and hedging words (downgrading unsupported items without mutating inputs).
  3. Appends baseline checklist rows for missing budget, timeline, or definition of done as unconfirmed items to verify.
  4. Runs a second-pass confirmation critic on surviving confirmed items against the full prompt (critic can only confirm or downgrade—never upgrade or rewrite).

### Engine 2: Clarification Intelligence (`backend/clarification_engine/`)
* **Public Entrypoints:**
  - `generate_questions(original_prompt, requirements) -> QuestionSet`
  - `generate_adaptive_questions(original_prompt, requirements, previous_questions, answers) -> AdaptiveQuestionSet`
* **Behavior:**
  - Filters to unclear/missing requirements, groups compatible gaps, and emits typed questions (`single_choice`, `multi_choice`, `text`, `yes_no`) with `required`, `allow_other`, `depends_on`, `show_if`, `rationale`, and `priority`.
  - Connected to shared contracts via `backend/orchestration/live_adapters.py`, which normalizes `"Not sure yet"` choices to the shared `defer` option, converts explicit `depends_on` links into conditional dependencies, and ranks open questions using priority + impact/risk/effort.

### Engine 3: Decision Validation & Semantic Lock (`backend/decision_engine/`)
* **Public Entrypoints:**
  - `generate_interpretations(state: ProjectState) -> list[Question]`
  - `generate_scenarios(state: ProjectState) -> list[Question]`
  - `process_decision(state: ProjectState, decision: Decision) -> ProjectState`
  - `get_semantic_lock(state: ProjectState) -> SemanticLock`
* **Decision Semantics:**
  - Pure functional state updates (never mutates input state; returns a validated copy).
  - Supports choice option IDs, unique multi-choice ID lists, `YYYY-MM-DD` dates, finite numbers, booleans, and non-blank text.
  - `approve` confirms the selected option (not speculative AI implications); `defer` or `approve` + `defer` leaves the target unresolved; `reject` with `null` answer rejects the offered question/proposal without necessarily excluding the entire parent feature unless it is a direct scope question (`Include: <exact description>` / `Exclude: <exact description>`).
  - Protects optional parent scope: answering a sub-detail records a confirmed rule without silently upgrading an unresolved parent feature.
  - Rejects stale answers, reused decision IDs, and silent reversals of already-answered questions (`ValueError` → HTTP `422`).

### Engine 4: Orchestration, Persistence & Brief (`backend/orchestration/`, `backend/main.py`)
* **Behavior:**
  - Executes the LangGraph workflow (`BRIEFREADY_USE_LANGGRAPH=true`) and persists complete validated `ProjectState` JSON in SQLite with an optimistic concurrency version counter (separate DB files for `mock` and `live` modes by default).
  - Generates a deterministic Project Brief and Markdown export strictly from confirmed scope while keeping unresolved, deferred, or blocked items explicitly visible.

---

## 4. Environment Setup & Multi-Provider Failover

Copy `.env.example` to `.env` in the repository root and configure your keys. **Never commit `.env` or share it via Live Share.**

```dotenv
# Runtime mode: 'live' uses real configured AI providers; 'mock' accepts only the fixed bakery fixture
BRIEFREADY_MODE=live

# Workflow mode: 'optimized' (combined intelligence call), 'advanced' (legacy separate calls), or 'core' (clarification only)
BRIEFREADY_WORKFLOW=optimized
BRIEFREADY_USE_LANGGRAPH=true

# Comma-separated provider failover order (missing cloud keys are skipped automatically)
BRIEFREADY_LLM_PROVIDERS=groq,gemini

# Groq configuration
GROQ_API_KEY=
GROQ_MODEL=openai/gpt-oss-20b

# Google Gemini configuration
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.1-flash-lite

# Local Ollama configuration (use BRIEFREADY_LLM_PROVIDERS=ollama for zero cloud calls)
OLLAMA_MODEL=qwen2.5:7b

# Optional OpenRouter configuration
OPENROUTER_API_KEY=
OPENROUTER_MODEL=
OPENROUTER_FALLBACK_MODELS=

# Local SQLite cache for exact successful AI responses (up to 24h in data/llm_cache.sqlite3)
# Disable (false) when handling sensitive client prompts
BRIEFREADY_LLM_CACHE=true

# Optional per-call token budget override (256–32768); blank uses stage-specific defaults
BRIEFREADY_MAX_COMPLETION_TOKENS=

# Optional custom SQLite path (defaults to data/briefready_<mode>.sqlite3)
BRIEFREADY_DB_PATH=
```

### Provider Failover & Offline Operation
* **Failover:** `backend/shared/llm_client.py` validates every provider response against the target Pydantic schema, enforces bounded per-request timeouts, and applies temporary in-memory cooldowns on quota (`429`), outage (`503`), or configuration errors before trying the next provider in `BRIEFREADY_LLM_PROVIDERS`.
* **Fully Offline Mode:** Install [Ollama](https://ollama.com/download), pull the local model (`ollama pull qwen2.5:7b`), set `BRIEFREADY_LLM_PROVIDERS=ollama` and `BRIEFREADY_MODE=live`, and run with no external cloud requests.

---

## 5. Quickstart & Local Commands

### 1. Install Dependencies (Windows PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 2. Run Offline Test Suite
```powershell
python -m pytest -q -rs
```
*(Runs deterministic and mocked-LLM unit/integration tests across all four engines without making live API calls.)*

### 3. Manual Smoke & Engine Walkthrough Scripts
```powershell
# Verify live structured LLM output with your configured .env providers
python -m scripts.check_shared_llm

# Test Engine 1 live requirement extraction
python -m scripts.run_part1

# Test Engine 3 decision walkthrough (add --live for live card generation)
python -m scripts.run_part3

# Troubleshoot Engine 4 orchestration bypassing LangGraph
python -m scripts.run_part4 --reference
```

### 4. Start the Backend Server & Frontend
```powershell
# Start FastAPI on http://127.0.0.1:8000 (interactive Swagger UI at /docs)
python -m uvicorn backend.main:app --reload
```
Open `index.html` in your browser (or serve it via FastAPI) to use the monochrome two-pane workspace with Light/Dark theme switching, proximity-reactive action buttons, clarification cards, live Semantic Lock status, and Markdown brief export.

---

## 6. REST API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service health check. |
| `GET` | `/llm/status` | Shows configured provider order, active cooldowns, and last successful provider (never exposes API keys). |
| `POST` | `/projects` | Creates a new project from `{"prompt": "..."}`, runs extraction + initial questions, and persists `ProjectState`. |
| `GET` | `/projects/{project_id}` | Retrieves the full persisted `ProjectState` and version counter. |
| `POST` | `/projects/{project_id}/answers` | Submits a client `Decision`, updates Semantic Lock, runs adaptive follow-ups, and saves new state. |
| `GET` | `/projects/{project_id}/brief` | Returns the structured deterministic Project Brief JSON. |
| `GET` | `/projects/{project_id}/brief/markdown` | Returns the formatted Markdown Project Brief. |

### Error Status Codes
* **`404 Not Found`:** Unknown `project_id`.
* **`409 Conflict`:** Optimistic concurrency version mismatch (stale concurrent update).
* **`422 Unprocessable Entity`:** Empty prompt, malformed payload, invalid decision target/type, or attempt to overwrite an already-answered decision.
* **`503 Service Unavailable`:** Upstream LLM provider failure (`LLMError`) or missing required runtime dependency.

---

## 7. Known Limitations, MVP Scope & Security

* **Human Review Still Required:** Deterministic quote matching and second-pass LLM critique catch ungrounded claims, but do not guarantee semantic perfection. Free-text contradictions across separate questions are not automatically resolved.
* **MVP Boundaries:** Single-team local MVP with no user authentication, tenant isolation, or public deployment hardening (keep bound to `127.0.0.1` unless fronted by proper auth/TLS). Explicit decision-reversal workflows and persistent manual brief edits are outside current backend scope.
* **Credential Hygiene:** Keep `.env` strictly local (already ignored in `.gitignore` and `.vsls.json`). If `BRIEFREADY_LLM_CACHE=true`, remember that `data/llm_cache.sqlite3` caches prompt/response pairs locally on disk.
