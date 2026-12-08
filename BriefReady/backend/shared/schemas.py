"""Shared Pydantic contracts used by every BriefReady backend component."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Requirement(Contract):
    id: str
    description: str
    status: Literal["confirmed", "unclear", "missing"]
    source: Literal["client_prompt", "client_decision", "ai_suggestion"]
    evidence: str | None = None
    decision_id: str | None = None
    original_evidence: str | None = None
    unresolved: list[str] = Field(default_factory=list)
    polarity: Literal["include", "exclude", "undecided"] = "undecided"

class Dependency(Contract):
    prerequisite_id: str
    dependent_id: str
    condition: str | None = None
    kind: Literal["hard", "soft", "conditional", "unverified"] = "unverified"

class Option(Contract):
    id: str
    label: str
    implications: list[str] = Field(default_factory=list)

class Question(Contract):
    id: str
    requirement_ids: list[str]
    text: str
    kind: Literal["clarification", "interpretation", "scenario"] = "clarification"
    answer_type: Literal["choice", "multi_choice", "text", "number", "date", "boolean"]
    required: bool = True
    allow_other: bool = False
    depends_on: str | None = None
    show_if: str | None = None
    condition_issue: str | None = None
    resolution_hint: Literal["scope", "field", "detail", "rule"] = "rule"
    options: list[Option] = Field(default_factory=list)
    why: str = ""
    impact: int = Field(default=1, ge=1, le=5)
    risk: int = Field(default=1, ge=1, le=5)
    effort: int = Field(default=1, ge=1, le=5)
    priority: float = 0
    status: Literal["open", "answered", "deferred", "inactive"] = "open"

class Resolution(Contract):
    """Explicit human instruction, not an LLM verdict. Full resolution is opt-in."""
    requirement_id: str
    mode: Literal["full", "detail"]
    polarity: Literal["include", "exclude"] | None = None
    details: list[str] = Field(default_factory=list)

class Decision(Contract):
    id: str
    question_id: str
    answer: str | int | float | bool | list[str] | None = None
    action: Literal["approve", "reject", "defer"]
    requirement_ids: list[str] = Field(default_factory=list)
    resolution: Resolution | None = None
    record_only: bool = False  # Explicit opt-out of automatic field resolution.

class SemanticLock(Contract):
    must_implement: list[str] = Field(default_factory=list)
    must_not_implement: list[str] = Field(default_factory=list)
    requires_approval: list[str] = Field(default_factory=list)

class ProjectState(Contract):
    project_id: str
    original_prompt: str
    requirements: list[Requirement] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    clarification_notes: list[str] = Field(default_factory=list)
    intelligence_pending: bool = False
    pending_adaptive_ids: list[str] = Field(default_factory=list)
    intelligence_warning: str | None = None
    edited_markdown: str | None = None
    edited_markdown_base: str | None = None

class Deliverable(Contract):
    description: str
    requirement_ids: list[str]
    status: Literal["ready", "blocked"]
    acceptance_criteria: list[str] = Field(default_factory=list)

class ProjectBrief(Contract):
    project_id: str
    original_prompt: str
    requirements: list[Requirement]
    decisions: list[Decision]
    open_questions: list[Question]
    dependencies: list[Dependency] = Field(default_factory=list)
    clarification_notes: list[str] = Field(default_factory=list)
    deliverables: list[Deliverable]
    implementation_plan: list[str]
    semantic_lock: SemanticLock
    markdown: str
    not_applicable_requirement_ids: list[str] = Field(default_factory=list)
    edited_markdown: str | None = None
    edited_markdown_stale: bool = False
    draft_revision: str = ""
