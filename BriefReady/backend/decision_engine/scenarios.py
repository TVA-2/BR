from backend.shared.schemas import ProjectState, Question
from .ambiguity import generate_cards


def generate_scenarios(state: ProjectState) -> list[Question]:
    return generate_cards(state, 'scenario')
