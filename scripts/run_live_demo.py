"""Run one real Gemini-backed project analysis and print its draft brief.

This is a manual smoke test, not part of pytest. It creates a project in the
configured live SQLite database and consumes Gemini API quota.
"""
import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from backend.orchestration.engine import get_service
from backend.shared.llm_client import LLMError

DEFAULT_PROMPT = (
    "Build a website for Sweet Crumbs bakery. Customers can browse cakes and order online. "
    "Maybe include online payments. Customers must not be forced to create an account. "
    "We deliver in selected areas. The design should be modern. We have not finalized the launch date."
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one live BriefReady backend workflow.")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT, help="Client request to analyze")
    args = parser.parse_args()

    if os.getenv("BRIEFREADY_MODE", "live").strip().lower() != "live":
        parser.error("Set BRIEFREADY_MODE=live before running this live demo.")

    try:
        service = get_service()
        state = service.analyze_project(args.prompt)
        brief = service.generate_brief(state.project_id)
    except LLMError as exc:
        print(f"Gemini workflow failed: {exc}")
        return 1
    except Exception as exc:
        print(f"BriefReady workflow failed: {type(exc).__name__}: {exc}")
        return 1

    print(f"Project created: {state.project_id}")
    print("\nRequirements:")
    for item in state.requirements:
        print(f"- [{item.status}] {item.id}: {item.description}")
        if item.evidence:
            print(f"  Evidence: {item.evidence}")
    print("\nQuestions:")
    for question in state.questions:
        print(f"- {question.id} ({question.kind}, priority {question.priority:g}): {question.text}")
        for option in question.options:
            print(f"    {option.id}: {option.label}")
    print("\nDraft brief:\n")
    print(brief.markdown)
    print(f"\nSaved in the configured live database. Project ID: {state.project_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
