> v0.5 update: see [START_HERE.md](START_HERE.md) for optimized mode, optional OpenRouter and cache.

# BriefReady v0.4 — provider failover

The shared gateway preserves `generate_structured(prompt, schema)` and uses the same application, contracts and database. All live calls validate the response against the existing Pydantic model. Mock mode remains separate and is never used as a fallback. Existing installations default to Gemini-only unless you set `BRIEFREADY_LLM_PROVIDERS`.

## Windows setup

1. Back up the existing project. Extract this ZIP into a new folder, or merge the files listed in RELEASE_NOTES.md. Keep your existing private `.env` and database; never upload credentials. If extracting into a new folder, create a venv and install requirements, as described in README.md. No new Python packages are needed beyond existing requirements (httpx is already included).
2. For Groq, create a key once at https://console.groq.com/keys. Add the following to the existing `.env` (replace any duplicate variables):

```dotenv
BRIEFREADY_MODE=live
BRIEFREADY_WORKFLOW=advanced
BRIEFREADY_USE_LANGGRAPH=true
BRIEFREADY_LLM_PROVIDERS=groq,gemini,ollama
GROQ_API_KEY=YOUR_REAL_KEY
GROQ_MODEL=openai/gpt-oss-20b
OLLAMA_MODEL=qwen2.5:7b
```

Keep the existing GEMINI_API_KEY and GEMINI_MODEL if desired. You can remove `gemini` from the order if it is not usable. Missing cloud credentials are skipped. Groq account limits and model access are not guaranteed. You can use `BRIEFREADY_LLM_PROVIDERS=groq` initially, without installing Ollama.

3. For a local provider install Ollama from https://ollama.com/download/windows, then open a PowerShell terminal and run `ollama pull qwen2.5:7b`. This is a several-GB model download; a smaller `qwen2.5:3b` can be used if memory is limited, with potentially lower accuracy. Start the Ollama application if it is not running. `ollama list` should show the downloaded model. Disable Ollama cloud features if available in your installation. For a strictly offline run disconnect the internet after download and test the full workflow.
4. Stop the old Uvicorn process. In the project root, run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs
.\.venv\Scripts\python.exe -m scripts.check_shared_llm
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000/ and test a new request. `/llm/status` shows configured provider order, current cooldowns and last successful provider in that process, not a real-time health probe. The browser shows the last successful provider, which may change between stages. API keys never appear there.

## Test providers separately

Before starting the server, set `$env:BRIEFREADY_LLM_PROVIDERS = 'groq'` or `'ollama'` and run the smoke test plus a full live request. The PowerShell environment overrides `.env`; use `Remove-Item Env:BRIEFREADY_LLM_PROVIDERS -ErrorAction SilentlyContinue` to restore the file's order. To rehearse offline, use `ollama` alone, live mode, no internet, and a new arbitrary prompt. Try core mode if local latency is too high. An offline smoke test alone is insufficient to prove the advanced workflow works with your local hardware.

## Limits

Failover is per structured generation call, with bounded transport timeouts and in-memory cooldowns after quota, unavailable, and selected configuration errors. The first provider failure may take time; the next provider can still fail. Cooldowns reset when the server restarts. There is no guaranteed unlimited cloud quota or guaranteed local accuracy/speed. The entire prompt is sent to each attempted cloud provider, so only use cloud providers permitted for your client data. Use Ollama-only to keep prompts local. No live cloud credentials, downloaded models or actual provider requests were available in the packaging environment. The failover tests simulate provider responses. LangGraph tests must be run locally with the dependency installed. No response cache or stage-level checkpointing was added in this release.
