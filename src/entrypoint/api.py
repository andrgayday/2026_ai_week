from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from src.api.errors import register_model_error_handlers
from src.api.main import api_router
from src.core.config import Settings
from src.di.container import create_container
from src.infrastructure.sqlite import SQLiteDatabase

WEB_DIR = Path(__file__).resolve().parents[1] / "web"


class RevalidatedStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    try:
        await app.state.database.initialize()
        yield
    finally:
        await app.state.dishka_container.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    database = SQLiteDatabase(settings.SQLITE_PATH)
    app = FastAPI(title="Проверка видео", version="0.1.0", lifespan=lifespan)
    app.state.database = database
    setup_dishka(create_container(settings, database), app)
    register_model_error_handlers(app)

    app.include_router(api_router)
    app.mount("/static", RevalidatedStaticFiles(directory=WEB_DIR / "static"), name="static")

    @app.get("/projects", response_class=FileResponse, include_in_schema=False)
    @app.get("/projects/{project_id:int}", response_class=FileResponse, include_in_schema=False)
    @app.get(
        "/projects/{project_id:int}/description",
        response_class=FileResponse,
        include_in_schema=False,
    )
    @app.get(
        "/projects/{project_id:int}/notes/{note_id:int}/compliance",
        response_class=FileResponse,
        include_in_schema=False,
    )
    @app.get(
        "/projects/{project_id:int}/notes/{note_id:int}/materials",
        response_class=FileResponse,
        include_in_schema=False,
    )
    @app.get("/requirements", response_class=FileResponse, include_in_schema=False)
    @app.get("/broadcast-reviews", response_class=FileResponse, include_in_schema=False)
    @app.get("/materials", response_class=FileResponse, include_in_schema=False)
    async def workspace() -> FileResponse:
        return FileResponse(WEB_DIR / "criteria.html", headers={"Cache-Control": "no-cache"})

    @app.get("/", response_class=RedirectResponse, include_in_schema=False)
    @app.get("/criteria", response_class=RedirectResponse, include_in_schema=False)
    @app.get("/chat", response_class=RedirectResponse, include_in_schema=False)
    @app.get("/assessment", response_class=RedirectResponse, include_in_schema=False)
    async def projects() -> RedirectResponse:
        return RedirectResponse("/projects")

    @app.get("/health")
    async def health_check() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
