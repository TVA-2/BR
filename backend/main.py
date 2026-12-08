"""Local MVP API. Run on loopback; not a public multi-tenant service."""
import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Depends, Request
from fastapi.responses import JSONResponse, PlainTextResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict

from backend.shared.schemas import Decision, ProjectBrief, ProjectState
from backend.orchestration.database import ProjectNotFound, StateConflict
from backend.orchestration.engine import ProjectService, get_service
from backend.orchestration.graph import WorkflowConfigurationError

# Load mode/database settings before /health is called; process environment wins.
load_dotenv(Path(__file__).resolve().parents[1] / '.env')


class ProjectRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    prompt: str = Field(min_length=1, max_length=30000)


class BriefEditRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    markdown: str | None = Field(default=None, max_length=250000)
    revision: str = Field(min_length=64, max_length=64)


def create_app(service: ProjectService | None = None, mode: str | None = None) -> FastAPI:
    app = FastAPI(title='BriefReady API', version='0.5.0')
    app.add_middleware(CORSMiddleware,
                       allow_origins=['http://localhost:3000', 'http://127.0.0.1:3000'],
                       allow_methods=['GET', 'POST', 'PUT'], allow_headers=['Content-Type'])

    def dependency():
        return service if service is not None else get_service()

    def error(code, message):
        return JSONResponse(status_code=code, content={'detail': message})

    @app.exception_handler(ProjectNotFound)
    async def not_found(request: Request, exc: ProjectNotFound):
        return error(404, str(exc))

    @app.exception_handler(StateConflict)
    async def conflict(request: Request, exc: StateConflict):
        return error(409, str(exc))

    @app.exception_handler(NotImplementedError)
    async def not_ready(request: Request, exc: NotImplementedError):
        return error(503, 'A team module is not implemented yet. Use explicit mock mode for the bakery demo.')

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc: ValueError):
        # Decision engine uses safe ValueError messages for client validation.
        return error(422, str(exc) if type(exc) is ValueError else 'Invalid project or engine data.')

    @app.exception_handler(RuntimeError)
    async def runtime(request: Request, exc: RuntimeError):
        # Import lazily so the app can start before Person 1 is merged.
        try:
            from backend.shared.llm_client import LLMError
        except ImportError:
            LLMError = ()
        if isinstance(exc, (LLMError, WorkflowConfigurationError)):
            return error(503, str(exc))
        return error(500, 'Internal workflow error.')

    @app.get('/health')
    def health():
        return {'status': 'ok', 'mode': mode or os.getenv('BRIEFREADY_MODE', 'live').lower()}

    @app.get('/llm/status')
    def llm_status():
        from backend.shared.llm_client import provider_status
        return provider_status()

    @app.post('/projects', response_model=ProjectState, status_code=201)
    def create_project(body: ProjectRequest, svc: ProjectService = Depends(dependency)):
        return svc.analyze_project(body.prompt)

    @app.get('/projects/{project_id}', response_model=ProjectState)
    def get_project(project_id: str, svc: ProjectService = Depends(dependency)):
        return svc.get_project(project_id)

    @app.post('/projects/{project_id}/answers', response_model=ProjectState)
    def answer(project_id: str, decision: Decision, svc: ProjectService = Depends(dependency)):
        return svc.submit_answer(project_id, decision)

    @app.post('/projects/{project_id}/intelligence/retry', response_model=ProjectState)
    def retry_intelligence(project_id: str, svc: ProjectService = Depends(dependency)):
        return svc.retry_intelligence(project_id)

    @app.post('/projects/{project_id}/explore/{requirement_id}/{kind}', response_model=ProjectState)
    def explore(project_id: str, requirement_id: str, kind: str, svc: ProjectService = Depends(dependency)):
        return svc.explore(project_id, requirement_id, kind)

    @app.get('/projects/{project_id}/brief', response_model=ProjectBrief)
    def brief(project_id: str, svc: ProjectService = Depends(dependency)):
        return svc.generate_brief(project_id)

    @app.put('/projects/{project_id}/brief/edit', response_model=ProjectBrief)
    def edit_brief(project_id: str, body: BriefEditRequest, svc: ProjectService = Depends(dependency)):
        return svc.edit_brief(project_id, body.markdown, body.revision)

    @app.get('/projects/{project_id}/brief/markdown', response_class=PlainTextResponse)
    def markdown(project_id: str, svc: ProjectService = Depends(dependency)):
        brief = svc.generate_brief(project_id)
        text = brief.edited_markdown if brief.edited_markdown is not None and not brief.edited_markdown_stale else brief.markdown
        return PlainTextResponse(text, media_type='text/markdown',
                                 headers={'Content-Disposition': 'attachment; filename="briefready.md"'})

    # Resolve repository root so index.html is served reliably on Render and locally
    root_dir = Path(__file__).resolve().parents[1]
    frontend = root_dir / 'frontend'
    if frontend.is_dir():
        app.mount('/assets', StaticFiles(directory=frontend), name='assets')

    index_file = root_dir / 'index.html'
    if index_file.is_file():
        @app.get('/', include_in_schema=False)
        def index():
            return FileResponse(index_file, headers={'Cache-Control': 'no-cache'})

    return app


app = create_app()
