"""Integration contract tests for the real four engines with deterministic LLM replies."""
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.orchestration.database import ProjectRepository
from backend.orchestration.engine import ProjectService
from backend.orchestration.graph import live_engines
from backend.shared.schemas import Decision
from backend.requirement_engine.engine import (
    ExtractionResult, ExtractedRequirement, CriticResult, CriticVerdict,
)
from backend.clarification_engine.models import (
    QuestionSet, ClarificationQuestion, QuestionOption,
    AdaptiveQuestionSet,
)
from backend.decision_engine.ambiguity import DraftResult

PROMPT = (
    "Build a bakery website. Customers can order cakes online. "
    "Maybe add online payments."
)


def _initial_questions():
    return QuestionSet(
        questions=[
            ClarificationQuestion(
                id="Q-P2-001",
                requirement_ids=["REQ-002"],
                question="How should customers pay?",
                rationale="Determines whether online payment functionality is in scope.",
                priority="high",
                answer_type="single_choice",
                options=[
                    QuestionOption(label="Online payment", value="online"),
                    QuestionOption(label="Payment at store only", value="store"),
                    QuestionOption(label="Not sure yet", value="not_sure_yet"),
                ],
            ),
            ClarificationQuestion(
                id="Q-P2-002",
                requirement_ids=["REQ-003"],
                question="What is the launch deadline?",
                rationale="A date is needed before scheduling implementation.",
                priority="medium",
                answer_type="short_text",
                depends_on="Q-P2-001",
                show_if="The selected payment approach requires a launch date.",
            ),
        ],
        coverage_notes=["Lower-priority gaps may need a later review."],
    )


def test_live_engines_expose_all_required_contracts():
    engines = live_engines()
    for name in (
        "analyze", "dependencies", "questions", "rank", "interpretations",
        "scenarios", "decide", "lock", "adaptive_questions",
    ):
        assert callable(getattr(engines, name))


def test_four_real_engines_work_together_with_stubbed_llm(monkeypatch, tmp_path):
    from backend.requirement_engine import engine as p1
    from backend.clarification_engine import engine as p2
    from backend.decision_engine import ambiguity as p3_ambiguity

    extraction = ExtractionResult(requirements=[
        ExtractedRequirement(
            description="Online cake ordering", area="features", status="confirmed",
            evidence="Customers can order cakes online.",
            unresolved=["Order confirmation method"], polarity="include",
        ),
        ExtractedRequirement(
            description="Online payments", area="features", status="unclear",
            evidence="Maybe add online payments.",
            unresolved=["Whether online payments are in scope"], polarity="undecided",
        ),
    ])
    critic = CriticResult(verdicts=[
        CriticVerdict(id="REQ-001", verdict="supported", reason="The quote supports the stated goal."),
    ])
    p1_calls = []

    def fake_p1(prompt, schema):
        p1_calls.append(schema)
        if schema is ExtractionResult:
            return extraction
        if schema is CriticResult:
            return critic
        raise AssertionError(f"Unexpected Person 1 schema: {schema}")

    p2_calls = []

    def fake_p2(prompt, schema):
        p2_calls.append(schema)
        if schema is QuestionSet:
            return _initial_questions()
        if schema is AdaptiveQuestionSet:
            return AdaptiveQuestionSet(
                questions=[ClarificationQuestion(
                    id="Q-P2-003",
                    requirement_ids=["REQ-003"],
                    question="What date should the bakery launch?",
                    rationale="The launch date remains missing.",
                    priority="high",
                    answer_type="short_text",
                )],
                explanation="A remaining date needs clarification.",
            )
        raise AssertionError(f"Unexpected Person 2 schema: {schema}")

    p3_calls = []

    def fake_p3(prompt, schema):
        p3_calls.append(schema)
        if schema is DraftResult:
            return DraftResult(questions=[])
        raise AssertionError(f"Unexpected Person 3 schema: {schema}")

    monkeypatch.setattr(p1, "generate_structured", fake_p1)
    monkeypatch.setattr(p2, "generate_structured", fake_p2)
    monkeypatch.setattr(p3_ambiguity, "generate_structured", fake_p3)

    service = ProjectService(
        ProjectRepository(tmp_path / "live-adapter.sqlite3"),
        live_engines(),
        use_langgraph=False,
    )
    client = TestClient(create_app(service, mode="live"))

    created = client.post("/projects", json={"prompt": PROMPT})
    assert created.status_code == 201
    state = created.json()
    project_id = state["project_id"]

    assert {r["status"] for r in state["requirements"]} >= {"confirmed", "unclear", "missing"}
    assert {q["id"] for q in state["questions"]} >= {"Q-P2-001", "Q-P2-002"}
    assert state["clarification_notes"] == ["Lower-priority gaps may need a later review."]
    assert any(
        d["prerequisite_id"] == "REQ-002"
        and d["dependent_id"] == "REQ-003"
        and d["kind"] == "conditional"
        for d in state["dependencies"]
    )

    answered = client.post(
        f"/projects/{project_id}/answers",
        json={
            "id": "DEC-P2-001",
            "question_id": "Q-P2-001",
            "answer": "store",
            "action": "approve",
            "requirement_ids": ["REQ-002"],
        },
    )
    assert answered.status_code == 200
    updated = answered.json()
    payment = next(r for r in updated["requirements"] if r["id"] == "REQ-002")
    assert payment["status"] == "confirmed"
    assert payment["polarity"] == "exclude"
    assert next(q for q in updated["questions"] if q["id"] == "Q-P2-001")["status"] == "answered"
    assert any(q["id"] == "Q-P2-003" for q in updated["questions"])

    brief = client.get(f"/projects/{project_id}/brief")
    assert brief.status_code == 200
    assert "Online payments" in brief.json()["semantic_lock"]["must_not_implement"]
    assert "Q-P2-003" in brief.text

    # P1 extraction+critic, P2 initial+adaptive, and P3's two public generation paths ran.
    assert p1_calls == [ExtractionResult, CriticResult]
    assert p2_calls == [QuestionSet, AdaptiveQuestionSet]
    assert len(p3_calls) >= 2


def test_multi_choice_contract_and_defer_option():
    from backend.shared.schemas import ProjectState, Question, Option, Requirement
    from backend.decision_engine.approvals import process_decision

    state = ProjectState(
        project_id="multi-choice-test",
        original_prompt="Choose delivery methods.",
        requirements=[Requirement(
            id="REQ-1", description="Delivery method", status="unclear",
            source="client_prompt", evidence="delivery methods", polarity="undecided",
        )],
        questions=[Question(
            id="Q-1", requirement_ids=["REQ-1"], text="Which methods should be offered?",
            answer_type="multi_choice", options=[
                Option(id="pickup", label="Pickup"),
                Option(id="delivery", label="Delivery"),
                Option(id="defer", label="Not decided yet"),
            ],
        )],
    )
    deferred = process_decision(
        state,
        Decision(id="D-1", question_id="Q-1", answer=["defer"], action="approve"),
    )
    assert deferred.decisions[-1].action == "defer"
    assert deferred.questions[0].status == "deferred"

    state.questions[0].status = "open"
    selected = process_decision(
        state,
        Decision(id="D-2", question_id="Q-1", answer=["pickup", "delivery"], action="approve"),
    )
    assert selected.decisions[-1].answer == ["pickup", "delivery"]
    assert selected.requirements[0].status == "unclear"


def test_conditional_dependency_does_not_become_hard_prerequisite():
    from backend.shared.schemas import ProjectState, Requirement, Dependency, SemanticLock
    from backend.orchestration.brief_generator import build_brief

    state = ProjectState(
        project_id="conditional-dependency-test",
        original_prompt="Two confirmed items with a conditional question relationship.",
        requirements=[
            Requirement(id="REQ-A", description="Payment choice", status="confirmed",
                        source="client_prompt", evidence="Payment choice", polarity="include"),
            Requirement(id="REQ-B", description="Launch date", status="confirmed",
                        source="client_prompt", evidence="Launch date", polarity="include"),
        ],
        dependencies=[Dependency(
            prerequisite_id="REQ-A", dependent_id="REQ-B",
            condition="Only show the follow-up after selecting online payment.",
            kind="conditional",
        )],
    )
    brief = build_brief(
        state,
        SemanticLock(must_implement=["Payment choice", "Launch date"]),
    )
    assert all(item.status == "ready" for item in brief.deliverables)
    assert brief.dependencies[0].kind == "conditional"
    assert "conditional" in brief.markdown
