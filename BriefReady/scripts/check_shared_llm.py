from pydantic import BaseModel
from backend.shared.llm_client import generate_structured, LLMError

class SmokeResponse(BaseModel):
    message: str

if __name__ == "__main__":
    print("Checking shared Gemini client...", flush=True)
    try:
        result = generate_structured('Return a message saying "BriefReady connected".', SmokeResponse)
        print(result.model_dump_json(indent=2))
    except LLMError as exc:
        print(f"LLM error: {exc}")
        raise SystemExit(1) from None