from pathlib import Path
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from backend.main import app
from backend.shared.schemas import ProjectState, Decision, Requirement

FIXTURES = Path(__file__).parent / "mock_data"

def test_bakery_fixture_matches_contract():
    state = ProjectState.model_validate_json((FIXTURES / "bakery_state.json").read_text())
    assert len(state.requirements) == 4
    assert all(r.evidence in state.original_prompt for r in state.requirements if r.evidence)

def test_decision_fixture_matches_contract():
    decision = Decision.model_validate_json((FIXTURES / "bakery_decision.json").read_text())
    assert decision.answer == "store"

def test_invalid_status_rejected():
    with pytest.raises(ValidationError):
        Requirement(id="X", description="test", status="invented", source="ai_suggestion")

def test_health():
    response = TestClient(app).get("/health")

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "ok"
    assert data["mode"] in ["mock", "live"]
