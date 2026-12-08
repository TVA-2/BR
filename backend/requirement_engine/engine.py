"""Part 1 public interface: raw request -> list[Requirement]."""
import json
from typing import Literal
from pydantic import BaseModel, Field
from backend.shared.schemas import Requirement
from backend.shared.llm_client import generate_structured
from backend.requirement_engine.prompts import EXTRACTION_PROMPT, CRITIC_PROMPT
from backend.requirement_engine.validator import validate_evidence, downgrade

Area = Literal["goal", "deliverables", "scope", "users", "features", "content",
               "quality_security", "timeline", "budget", "responsibilities",
               "dependencies", "approvals", "business_rules", "acceptance_criteria", "other"]


class ExtractedRequirement(BaseModel):
    description: str
    area: Area
    status: Literal["confirmed", "unclear", "missing"]
    evidence: str | None = None
    unresolved: list[str] = Field(default_factory=list)
    polarity: Literal["include", "exclude", "undecided"] = "undecided"


class ExtractionResult(BaseModel):
    requirements: list[ExtractedRequirement]


class CriticVerdict(BaseModel):
    id: str
    verdict: Literal["supported", "uncertain", "unsupported"]
    reason: str


class CriticResult(BaseModel):
    verdicts: list[CriticVerdict]


BASELINE_AREAS = {"budget": "Project budget", "timeline": "Project timeline",
                  "acceptance_criteria": "Definition of done"}


def analyze_requirements(prompt: str) -> list[Requirement]:
    if not prompt.strip():
        raise ValueError("Client request cannot be empty.")
    extracted = generate_structured(
        EXTRACTION_PROMPT + json.dumps(prompt, ensure_ascii=False), ExtractionResult
    )
    if not extracted.requirements:
        raise ValueError("No requirements extracted; review the request or retry.")
    requirements: list[Requirement] = []
    seen_areas = set()
    for item in extracted.requirements:
        if not item.description.strip():
            continue
        seen_areas.add(item.area)
        req = Requirement(
            id=f"REQ-{len(requirements) + 1:03d}",
            description=item.description.strip(),
            status=item.status,
            source="ai_suggestion" if item.status == "missing" else "client_prompt",
            evidence=item.evidence,
            unresolved=item.unresolved,
            polarity=item.polarity,
        )
        requirements.append(validate_evidence(req, prompt))
    if not requirements:
        raise ValueError("No usable requirements extracted.")
    # Coverage safety net, NOT proof that the original text omitted the area.
    # Missing here means no matching row was extracted; ask the user to verify.
    for area, label in BASELINE_AREAS.items():
        if area not in seen_areas:
            requirements.append(Requirement(
                id=f"REQ-{len(requirements) + 1:03d}",
                description=label,
                status="missing",
                source="ai_suggestion",
                unresolved=["No matching row extracted; verify against the original request."],
            ))
    candidates = [r for r in requirements if r.status == "confirmed"]
    if not candidates:
        return requirements
    payload = {"original_prompt": prompt,
               "candidates": [r.model_dump() for r in candidates]}
    review = generate_structured(
        CRITIC_PROMPT + json.dumps(payload, ensure_ascii=False), CriticResult
    )
    # No verdict or duplicate verdict means unverified. Critic can only downgrade.
    grouped: dict[str, list[CriticVerdict]] = {}
    for verdict in review.verdicts:
        grouped.setdefault(verdict.id, []).append(verdict)
    validated = []
    for req in requirements:
        if req.status == "confirmed":
            verdicts = grouped.get(req.id, [])
            if len(verdicts) != 1:
                req = downgrade(req, "Confirmation critic did not return one unique verdict.")
            elif verdicts[0].verdict != "supported":
                req = downgrade(req, "Confirmation requires review: " + verdicts[0].reason)
        validated.append(req)
    return validated