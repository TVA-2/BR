"""Public Part 3 interface. Original starter signatures unchanged."""
from .ambiguity import generate_interpretations
from .scenarios import generate_scenarios
from .approvals import process_decision
from .semantic_lock import get_semantic_lock

__all__ = ['generate_interpretations', 'generate_scenarios', 'process_decision', 'get_semantic_lock']
