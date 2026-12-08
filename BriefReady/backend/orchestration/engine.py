"""Public Part 4 contracts and application service."""
import os
import hashlib
from pathlib import Path
from uuid import uuid4
from functools import lru_cache
from dotenv import load_dotenv

from backend.shared.schemas import ProjectState, Decision, ProjectBrief
from .database import ProjectRepository, StateConflict
from .graph import Engines, Workflow, live_engines
from .brief_generator import build_brief

ROOT = Path(__file__).resolve().parents[2]


class ProjectService:
    def __init__(self, repository: ProjectRepository, engines: Engines, use_langgraph: bool = True, profile: str = "advanced"):
        self.repository = repository
        self.engines = engines
        self.workflow = Workflow(engines, use_langgraph=use_langgraph, profile=profile)

    def analyze_project(self, prompt: str) -> ProjectState:
        if not prompt.strip() or len(prompt) > 30000:
            raise ValueError('Client request must contain 1–30000 characters.')
        project = ProjectState(project_id=str(uuid4()), original_prompt=prompt)
        result = self.workflow.run(project)
        self.repository.create(result)
        return result

    def get_project(self, project_id: str) -> ProjectState:
        return self.repository.load(project_id)[0]

    def submit_answer(self, project_id: str, decision: Decision) -> ProjectState:
        before, version = self.repository.load(project_id)
        after = self.workflow.run(before, decision)
        if after != before:
            self.repository.save(after, version)
        return after

    def retry_intelligence(self, project_id: str) -> ProjectState:
        before, version = self.repository.load(project_id)
        after = self.workflow.retry_pending(before)
        if after != before:
            self.repository.save(after, version)
        return after

    def explore(self, project_id: str, requirement_id: str, kind: str) -> ProjectState:
        from .state import merge_questions
        from backend.decision_engine.ambiguity import eligible_ids
        before, version = self.repository.load(project_id)
        if kind not in ('interpretation', 'scenario'):
            raise ValueError('Unknown exploration kind.')
        if requirement_id not in {r.id for r in before.requirements}:
            raise ValueError('Unknown requirement.')
        from backend.shared.conditions import not_applicable_ids
        if requirement_id in not_applicable_ids(before) or requirement_id not in eligible_ids(before, kind):
            return before
        focused = before.model_copy(deep=True)
        # The original prompt is retained; limit target scope to one requirement.
        focused.requirements = [r for r in focused.requirements if r.id == requirement_id]
        fn = self.engines.interpretations if kind == 'interpretation' else self.engines.scenarios
        candidates = [q for q in fn(focused) if q.kind == kind and q.requirement_ids == [requirement_id]]
        after = before.model_copy(deep=True)
        merge_questions(after, candidates)
        data = self.workflow.map_dependencies({'project': after})
        after = self.workflow.rank(data)['project']
        if after != before:
            self.repository.save(after, version)
        return after

    def generate_brief(self, project_id: str) -> ProjectBrief:
        state = self.get_project(project_id)
        return build_brief(state, self.engines.lock(state.model_copy(deep=True)))

    def edit_brief(self, project_id: str, markdown: str | None, revision: str) -> ProjectBrief:
        state, version = self.repository.load(project_id)
        brief = build_brief(state, self.engines.lock(state.model_copy(deep=True)))
        if revision != brief.draft_revision:
            raise StateConflict('Brief changed; reload before editing.')
        state.edited_markdown = markdown
        state.edited_markdown_base = hashlib.sha256(brief.markdown.encode('utf-8')).hexdigest() if markdown is not None else None
        self.repository.save(state, version)
        return build_brief(state, self.engines.lock(state.model_copy(deep=True)))


@lru_cache(maxsize=1)
def get_service() -> ProjectService:
    # Load local settings for API mode/database as well as the LLM adapter.
    load_dotenv(ROOT / '.env')
    mode = os.getenv('BRIEFREADY_MODE', 'live').lower()
    if mode not in ('live', 'mock'):
        raise ValueError('BRIEFREADY_MODE must be live or mock.')
    if mode == 'mock':
        from .mock_engines import mock_engines
        engines = mock_engines()
    else:
        engines = live_engines()
    path = os.getenv('BRIEFREADY_DB_PATH') or ROOT / 'data' / f'briefready_{mode}.sqlite3'
    use_langgraph = os.getenv('BRIEFREADY_USE_LANGGRAPH', 'true').strip().lower() not in {'0', 'false', 'no'}
    return ProjectService(ProjectRepository(path), engines, use_langgraph=use_langgraph,
                          profile=os.getenv("BRIEFREADY_WORKFLOW", "optimized").strip().lower())


def analyze_project(prompt: str) -> ProjectState:
    return get_service().analyze_project(prompt)


def submit_answer(project_id: str, decision: Decision) -> ProjectState:
    return get_service().submit_answer(project_id, decision)


def generate_brief(project_id: str) -> ProjectBrief:
    return get_service().generate_brief(project_id)
