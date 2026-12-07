"""SQLite persistence; optimistic versions prevent concurrent lost updates."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from backend.shared.schemas import ProjectState


class ProjectNotFound(LookupError):
    pass


class StateConflict(RuntimeError):
    pass


class ProjectRepository:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        try:
            with conn:
                conn.execute('''CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY, state_json TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1
                )''')
                yield conn
        finally:
            conn.close()

    def create(self, state: ProjectState) -> None:
        with self.connection() as conn:
            conn.execute('INSERT INTO projects(project_id,state_json,version) VALUES(?,?,1)',
                         (state.project_id, state.model_dump_json()))

    def load(self, project_id: str) -> tuple[ProjectState, int]:
        with self.connection() as conn:
            row = conn.execute('SELECT state_json,version FROM projects WHERE project_id=?',
                               (project_id,)).fetchone()
        if row is None:
            raise ProjectNotFound('Project not found.')
        return ProjectState.model_validate_json(row[0]), row[1]

    def save(self, state: ProjectState, expected_version: int) -> None:
        with self.connection() as conn:
            result = conn.execute('UPDATE projects SET state_json=?, version=version+1 '
                                  'WHERE project_id=? AND version=?',
                                  (state.model_dump_json(), state.project_id, expected_version))
            if result.rowcount != 1:
                raise StateConflict('Project changed during this request. Reload and try again.')
