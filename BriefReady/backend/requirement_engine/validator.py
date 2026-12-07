"""Deterministic provenance checks; no LLM or API calls."""
import re
from backend.shared.schemas import Requirement

# Conservative screen. The separate critic handles semantic context.
HEDGE = re.compile(r"\b(?:maybe|perhaps|possibly|if possible|if necessary|if needed|might|not decided|not finalized|not finalised)\b", re.IGNORECASE)


def downgrade(requirement: Requirement, reason: str) -> Requirement:
    req = requirement.model_copy(deep=True)
    req.status = "unclear"
    req.polarity = "undecided"
    if reason not in req.unresolved:
        req.unresolved.append(reason)
    return req


def validate_evidence(requirement: Requirement, original_prompt: str) -> Requirement:
    """Initial extraction only: verify exact quotes, not later client decisions."""
    req = requirement.model_copy(deep=True)
    if req.source == "client_decision" or req.decision_id is not None:
        raise ValueError("Initial extraction cannot contain later client decisions.")
    exact = bool(req.evidence and req.evidence.strip() and req.evidence in original_prompt)
    if req.status == "missing":
        if exact:
            req.source = "client_prompt"
            return downgrade(req, "Relevant wording exists; clarify whether this is missing.")
        req.source = "ai_suggestion"
        req.evidence = None
        req.polarity = "undecided"
        return req
    if not exact or req.source != "client_prompt":
        req = downgrade(req, "No verified client evidence; review required.")
        req.source = "ai_suggestion"
        req.evidence = None
        return req
    if req.status == "confirmed" and (
        req.polarity == "undecided" or HEDGE.search(req.evidence or "")
    ):
        return downgrade(req, "Confirmation is hedged or lacks a firm inclusion/exclusion.")
    if req.status == "unclear":
        req.polarity = "undecided"
    return req