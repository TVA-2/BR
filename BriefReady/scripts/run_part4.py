"""Offline bakery integration demo. Default uses actual LangGraph (no API calls)."""
import argparse
import tempfile
from pathlib import Path
from backend.shared.schemas import Decision
from backend.orchestration.database import ProjectRepository
from backend.orchestration.engine import ProjectService
from backend.orchestration.mock_engines import mock_engines, bakery_fixture


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--reference', action='store_true', help='Explicitly bypass LangGraph for node-only testing.')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        svc = ProjectService(ProjectRepository(Path(tmp) / 'demo.sqlite3'), mock_engines(), not args.reference)
        state = svc.analyze_project(bakery_fixture().original_prompt)
        print('Created:', state.project_id)
        for q in state.questions:
            print(q.id, q.status, q.priority, q.text)
        d = Decision(id='DEC-001', question_id='Q-001', answer='store', action='approve', requirement_ids=['REQ-002'])
        state = svc.submit_answer(state.project_id, d)
        print(svc.generate_brief(state.project_id).markdown)


if __name__ == '__main__':
    main()
