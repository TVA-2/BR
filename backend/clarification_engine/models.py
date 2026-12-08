from typing import Literal
from pydantic import BaseModel, Field

class RequirementInput(BaseModel):
    id: str
    description: str
    status: Literal['confirmed','unclear','missing']
    source: str = 'client_prompt'
    evidence: str | None = None
    unresolved: list[str] = Field(default_factory=list)
    polarity: Literal['include','exclude','undecided'] = 'undecided'

class QuestionOption(BaseModel):
    label: str
    value: str

class ClarificationQuestion(BaseModel):
    id: str
    requirement_ids: list[str]
    question: str
    rationale: str
    priority: Literal['high','medium','low']
    answer_type: Literal['single_choice','multi_choice','short_text','long_text','yes_no','number','date']
    options: list[QuestionOption] = Field(default_factory=list)
    required: bool = True
    allow_other: bool = False
    depends_on: str | None = None
    show_if: str | None = None
    resolution_hint: Literal["scope", "field", "detail", "rule"] = "rule"

class QuestionSet(BaseModel):
    questions: list[ClarificationQuestion]
    coverage_notes: list[str] = Field(default_factory=list)

class Answer(BaseModel):
    question_id: str
    value: str | list[str]
    label: str | None = None

class AdaptiveQuestionSet(BaseModel):
    questions: list[ClarificationQuestion] = Field(default_factory=list)
    resolved_requirement_ids: list[str] = Field(default_factory=list)
    still_unclear_requirement_ids: list[str] = Field(default_factory=list)
    explanation: str = ''
