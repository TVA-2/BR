from pydantic import BaseModel
from backend.shared.llm_client import generate_structured, LLMError, provider_status

class SmokeResponse(BaseModel):
    message: str

if __name__ == "__main__":
    import os
    os.environ["BRIEFREADY_LLM_CACHE"] = "false"  # Connectivity check must hit a real provider.
    print("Checking shared AI gateway (cache bypassed)...", flush=True)
    try:
        result = generate_structured('Return a message saying "BriefReady connected".', SmokeResponse)
        print(result.model_dump_json(indent=2))
        print("Provider:", provider_status()["last_success"])
    except LLMError as exc:
        print(f"LLM error: {exc}")
        raise SystemExit(1) from None