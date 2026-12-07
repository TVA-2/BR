import pytest
from backend.shared.schemas import Requirement
from backend.shared.llm_client import LLMError
from backend.requirement_engine import engine
from backend.requirement_engine.validator import validate_evidence


def make_req(**kwargs):
    fields = dict(id="REQ-001", description="Online ordering", status="confirmed",
                  source="client_prompt", evidence="Order online", polarity="include")
    fields.update(kwargs)
    return Requirement(**fields)


def test_valid_exact_evidence():
    assert validate_evidence(make_req(), "Order online.").status == "confirmed"


def test_fabricated_quote_and_no_mutation():
    original = make_req(description="Stripe", evidence="Use Stripe")
    result = validate_evidence(original, "Order online.")
    assert result.status == "unclear" and result.evidence is None
    assert result.polarity == "undecided" and result.source == "ai_suggestion"
    assert original.status == "confirmed"


def test_hedge_is_downgraded():
    req = make_req(evidence="Maybe add payments")
    assert validate_evidence(req, "Maybe add payments.").status == "unclear"


def test_explicit_exclusion_preserved():
    req = make_req(description="Mandatory login", polarity="exclude", evidence="No mandatory login")
    assert validate_evidence(req, "No mandatory login.").polarity == "exclude"


def test_missing_is_not_approved():
    req = make_req(status="missing", evidence=None)
    result = validate_evidence(req, "Order online.")
    assert result.status == "missing" and result.source == "ai_suggestion"
    assert result.polarity == "undecided"


def test_missing_with_exact_evidence_is_unclear():
    result = validate_evidence(make_req(status="missing"), "Order online.")
    assert result.status == "unclear" and result.source == "client_prompt"


def test_empty_prompt():
    with pytest.raises(ValueError):
        engine.analyze_requirements("  ")


def test_extraction_critic_and_ids(monkeypatch):
    prompt = "Order online. No mandatory login. Maybe add payments."
    rows = engine.ExtractionResult(requirements=[
        dict(description="Online ordering", area="features", status="confirmed", evidence="Order online", polarity="include"),
        dict(description="Stripe integration", area="features", status="confirmed", evidence="Order online", polarity="include"),
        dict(description="Mandatory login", area="features", status="confirmed", evidence="No mandatory login", polarity="exclude"),
        dict(description="Online payments", area="features", status="unclear", evidence="Maybe add payments", polarity="include"),
    ])
    review = engine.CriticResult(verdicts=[
        dict(id="REQ-001", verdict="supported", reason="Explicit order request"),
        dict(id="REQ-002", verdict="unsupported", reason="Stripe not specified"),
        dict(id="REQ-003", verdict="supported", reason="Explicit prohibition"),
    ])
    def fake_generate(text, schema):
        if schema is engine.ExtractionResult:
            return rows
        assert schema is engine.CriticResult
        assert "REQ-002" in text
        return review
    monkeypatch.setattr(engine, "generate_structured", fake_generate)
    result = engine.analyze_requirements(prompt)
    assert [r.id for r in result] == [f"REQ-{i:03d}" for i in range(1, 8)]
    assert [r.status for r in result] == ["confirmed", "unclear", "confirmed", "unclear", "missing", "missing", "missing"]
    assert result[2].polarity == "exclude" and result[3].polarity == "undecided"
    assert all(r.evidence in prompt for r in result if r.evidence)


def test_missing_critic_verdict_fails_closed(monkeypatch):
    rows = engine.ExtractionResult(requirements=[dict(description="Online ordering", area="features", status="confirmed", evidence="Order online", polarity="include")])
    monkeypatch.setattr(engine, "generate_structured", lambda p, s: rows if s is engine.ExtractionResult else engine.CriticResult(verdicts=[]))
    assert engine.analyze_requirements("Order online.")[0].status == "unclear"


def test_duplicate_critic_verdict_fails_closed(monkeypatch):
    rows = engine.ExtractionResult(requirements=[dict(description="Online ordering", area="features", status="confirmed", evidence="Order online", polarity="include")])
    verdict = dict(id="REQ-001", verdict="supported", reason="Explicit")
    monkeypatch.setattr(engine, "generate_structured", lambda p, s: rows if s is engine.ExtractionResult else engine.CriticResult(verdicts=[verdict, verdict]))
    assert engine.analyze_requirements("Order online.")[0].status == "unclear"


def test_provider_failure_not_hidden(monkeypatch):
    def fail(*args):
        raise LLMError("Gemini unavailable")
    monkeypatch.setattr(engine, "generate_structured", fail)
    with pytest.raises(LLMError):
        engine.analyze_requirements("Order online.")