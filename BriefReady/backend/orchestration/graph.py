"""LangGraph workflow with explicit adapters and persisted human-feedback turns."""
from dataclasses import dataclass
from typing import Callable, TypedDict, NotRequired

from backend.shared.schemas import ProjectState, Requirement, Dependency, Question, Decision, SemanticLock
from .state import merge_questions, valid_dependencies, prepare_ranking, apply_ranking

QuestionOutput = list[Question] | tuple[list[Question], list[str]]


class WorkflowConfigurationError(RuntimeError):
    """Raised when required orchestration dependencies are unavailable."""


@dataclass(frozen=True)
class Engines:
    analyze: Callable[[str], list[Requirement]]
    dependencies: Callable[[ProjectState], list[Dependency]]
    questions: Callable[[ProjectState], QuestionOutput]
    rank: Callable[[ProjectState], list[Question]]
    interpretations: Callable[[ProjectState], list[Question]]
    scenarios: Callable[[ProjectState], list[Question]]
    decide: Callable[[ProjectState, Decision], ProjectState]
    lock: Callable[[ProjectState], SemanticLock]
    adaptive_questions: Callable[[ProjectState, Decision], QuestionOutput] | None = None
    coverage: Callable[[ProjectState], list[Question]] | None = None
    combined: Callable[[ProjectState], QuestionOutput] | None = None


def _merge_question_output(project: ProjectState, output: QuestionOutput) -> None:
    if isinstance(output, tuple):
        candidates, notes = output
        for note in notes:
            if note and note not in project.clarification_notes:
                project.clarification_notes.append(note)
    else:
        candidates = output
    merge_questions(project, candidates)


def live_engines() -> Engines:
    """Build real engines using the explicit Person 2/shared-schema adapter."""
    from backend.requirement_engine import engine as p1
    from backend.decision_engine import engine as p3
    from .live_adapters import (
        generate_adaptive_clarification_questions,
        generate_clarification_questions,
        map_explicit_question_dependencies,
        rank_all_open_questions,
        coverage_questions,
    )

    from .combined import combined_questions

    return Engines(
        analyze=p1.analyze_requirements,
        dependencies=map_explicit_question_dependencies,
        questions=generate_clarification_questions,
        rank=rank_all_open_questions,
        interpretations=p3.generate_interpretations,
        scenarios=p3.generate_scenarios,
        decide=p3.process_decision,
        lock=p3.get_semantic_lock,
        adaptive_questions=generate_adaptive_clarification_questions,
        coverage=coverage_questions,
        combined=combined_questions,
    )


class FlowState(TypedDict):
    project: ProjectState
    decision: NotRequired[Decision]
    route: NotRequired[str]


class Workflow:
    def __init__(self, engines: Engines, use_langgraph: bool = True, profile: str = "advanced"):
        self.engines = engines
        if profile not in ("core", "advanced", "optimized"):
            raise ValueError("Workflow must be core, advanced or optimized.")
        self.profile = profile
        self.compiled = self.build_graph() if use_langgraph else None

    def extract(self, data: FlowState):
        project = data['project'].model_copy(deep=True)
        project.requirements = self.engines.analyze(project.original_prompt)
        if len({r.id for r in project.requirements}) != len(project.requirements):
            raise RuntimeError('Requirement engine returned duplicate IDs.')
        return {'project': project}

    def apply_decision(self, data: FlowState):
        before = data['project']
        decision = data['decision']
        after = self.engines.decide(before.model_copy(deep=True), decision)
        if after == before:
            route = 'done'
        else:
            recorded = after.decisions[-1] if after.decisions else decision
            if self.engines.adaptive_questions is not None and recorded.action == 'approve':
                if self.profile == 'optimized':
                    self.try_adaptive(after, recorded)
                else:
                    output = self.engines.adaptive_questions(prepare_ranking(after), recorded)
                    _merge_question_output(after, output)
            route = 'rank' if recorded.action == 'defer' else 'refresh'
        return {'project': after, 'route': route}

    def try_adaptive(self, project: ProjectState, decision: Decision):
        from backend.shared.llm_client import LLMError
        try:
            output = self.engines.adaptive_questions(prepare_ranking(project), decision)
            _merge_question_output(project, output)
        except LLMError as exc:
            if decision.id not in project.pending_adaptive_ids:
                project.pending_adaptive_ids.append(decision.id)
            project.intelligence_warning = 'Answer saved. AI follow-up generation is pending: ' + str(exc)
        else:
            project.pending_adaptive_ids = [x for x in project.pending_adaptive_ids if x != decision.id]
            if not project.pending_adaptive_ids and not project.intelligence_pending:
                project.intelligence_warning = None

    def combined(self, data: FlowState):
        from backend.shared.llm_client import LLMError
        project = data['project'].model_copy(deep=True)
        try:
            if self.engines.combined is not None:
                _merge_question_output(project, self.engines.combined(project.model_copy(deep=True)))
            else:
                # Mock engines only: retain fixture behaviour without a cloud call.
                for fn in (self.engines.questions, self.engines.interpretations, self.engines.scenarios):
                    _merge_question_output(project, fn(project.model_copy(deep=True)))
        except LLMError as exc:
            project.intelligence_pending = True
            project.intelligence_warning = 'Requirements saved. Optional AI question generation is pending: ' + str(exc)
        else:
            project.intelligence_pending = False
            if not project.pending_adaptive_ids:
                project.intelligence_warning = None
        return {'project': project}

    def retry_pending(self, project: ProjectState):
        data = {'project': project.model_copy(deep=True)}
        if data['project'].intelligence_pending:
            data.update(self.combined(data))
        # Stop after the first repeated failure; don't burn quota retrying every turn.
        for did in list(data['project'].pending_adaptive_ids):
            if data['project'].intelligence_pending:
                break
            d = next((d for d in data['project'].decisions if d.id == did), None)
            if d is not None and self.engines.adaptive_questions is not None:
                self.try_adaptive(data['project'], d)
                if did in data['project'].pending_adaptive_ids:
                    break
        data.update(self.map_dependencies(data))
        return self.rank(data)['project']

    def map_dependencies(self, data: FlowState):
        project = data['project'].model_copy(deep=True)
        candidates = self.engines.dependencies(project.model_copy(deep=True))
        project.dependencies = valid_dependencies(project, candidates)
        return {'project': project}

    def interpretations(self, data: FlowState):
        project = data['project'].model_copy(deep=True)
        merge_questions(project, self.engines.interpretations(project.model_copy(deep=True)))
        return {'project': project}

    def scenarios(self, data: FlowState):
        project = data['project'].model_copy(deep=True)
        merge_questions(project, self.engines.scenarios(project.model_copy(deep=True)))
        return {'project': project}

    def questions(self, data: FlowState):
        project = data['project'].model_copy(deep=True)
        output = self.engines.questions(project.model_copy(deep=True))
        _merge_question_output(project, output)
        return {'project': project}

    def rank(self, data: FlowState):
        project = prepare_ranking(data['project'])
        if self.engines.coverage is not None:
            merge_questions(project, self.engines.coverage(project.model_copy(deep=True)))
            project = prepare_ranking(project)
        apply_ranking(project, self.engines.rank(project.model_copy(deep=True)))
        return {'project': project}

    def build_graph(self):
        try:
            from langgraph.graph import START, END, StateGraph
        except ImportError as exc:
            raise WorkflowConfigurationError(
                'LangGraph is required. Install project dependencies with: '
                'python -m pip install -r requirements.txt'
            ) from exc

        builder = StateGraph(FlowState)
        for name, fn in [
            ('extract', self.extract),
            ('apply_decision', self.apply_decision),
            ('interpretations', self.interpretations),
            ('scenarios', self.scenarios),
            ('questions', self.questions),
            ('combined', self.combined),
            ('map_dependencies', self.map_dependencies),
            ('rank', self.rank),
        ]:
            if name in ("interpretations", "scenarios") and self.profile != "advanced":
                continue
            if name == "questions" and self.profile == "optimized":
                continue
            if name == "combined" and self.profile != "optimized":
                continue
            builder.add_node(name, fn)

        builder.add_conditional_edges(
            START,
            lambda state: 'answer' if state.get('decision') is not None else 'new',
            {'answer': 'apply_decision', 'new': 'extract'},
        )
        builder.add_edge('extract', {'advanced': 'interpretations', 'core': 'questions', 'optimized': 'combined'}[self.profile])
        if self.profile == 'advanced':
            builder.add_edge('interpretations', 'scenarios')
            builder.add_conditional_edges(
                'scenarios',
                lambda state: 'refresh' if state.get('route') == 'refresh' else 'new',
                {'new': 'questions', 'refresh': 'map_dependencies'},
            )
        builder.add_edge('combined' if self.profile == 'optimized' else 'questions', 'map_dependencies')
        builder.add_edge('map_dependencies', 'rank')
        builder.add_conditional_edges(
            'apply_decision',
            lambda state: state['route'],
            {'done': END, 'rank': 'rank', 'refresh': 'interpretations' if self.profile == 'advanced' else 'map_dependencies'},
        )
        builder.add_edge('rank', END)
        return builder.compile()

    def run(self, project: ProjectState, decision: Decision | None = None) -> ProjectState:
        data: FlowState = {'project': project.model_copy(deep=True)}
        if decision is not None:
            data['decision'] = decision
        if self.compiled is not None:
            return self.compiled.invoke(data)['project']

        # Explicit reference runner for offline tests when LangGraph is unavailable.
        is_new_project = decision is None
        if is_new_project:
            data.update(self.extract(data))
        else:
            data.update(self.apply_decision(data))
            if data['route'] == 'done':
                return data['project']
            if data['route'] == 'rank':
                return self.rank(data)['project']
        # Initial clarification generation runs only for a new project. After an
        # answer, Person 2's adaptive generator (if applicable) supplies follow-ups;
        # the initial set is not regenerated on every turn.
        nodes = [self.interpretations, self.scenarios] if self.profile == "advanced" else []
        if is_new_project:
            nodes.append(self.combined if self.profile == "optimized" else self.questions)
        nodes.extend([self.map_dependencies, self.rank])
        for fn in nodes:
            data.update(fn(data))
        return data['project']
