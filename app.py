"""Jurisavya AI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from config import load_settings, public_config
from database.sample_repository import SAMPLE_SPECS, SampleRepository
from database.sqlite_repository import SqliteRepository
from routes import analytics, chat, contracts, documents, indexing, session, studio
from services import access
from services.errors import DocumentError
from services.ingest import ingest_bytes
from services.llm_gateway import LLMGateway


@dataclass
class AppContext:
    settings: object
    repo: object
    gateway: LLMGateway
    # Shared HTTP client for request-scoped gateways. It holds no credentials.
    http: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=60.0))
    retry_delay: float = 1.0


def build_repository(settings):
    if settings.hosted:
        return SampleRepository(settings)
    return SqliteRepository(settings.database_path)


def create_app(settings=None) -> FastAPI:
    settings = settings or load_settings()
    repository = build_repository(settings)
    gateway = LLMGateway(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ctx = app.state.ctx
        if ctx.settings.mode == "local":
            ctx.repo.init()
            if ctx.settings.seed_samples and ctx.repo.count_documents() == 0:
                _seed_samples(ctx)
        yield

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.ctx = AppContext(settings=settings, repo=repository, gateway=gateway)
    app.include_router(documents.router)
    app.include_router(chat.router)
    app.include_router(contracts.router)
    app.include_router(analytics.router)
    app.include_router(indexing.router)
    app.include_router(studio.router)
    app.include_router(session.router)
    app.mount("/static", StaticFiles(directory=settings.root / "static"), name="static")
    templates = Jinja2Templates(directory=str(settings.root / "templates"))

    @app.exception_handler(DocumentError)
    async def handle_document_error(_request: Request, exc: DocumentError):
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        if settings.hosted:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            if request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "app": settings.app_name,
            "mode": settings.mode,
            "ai_enabled": settings.ai_enabled,
            "hosted_byok": settings.hosted_byok,
            "workspace_protected": settings.workspace_protected,
        }

    @app.get("/api/config")
    def config():
        return public_config(settings)

    @app.post("/api/workspace/access")
    def workspace_access(request: Request):
        """Checks the access code sent in the header. The code is never stored server-side."""
        if settings.hosted and not settings.workspace_protected:
            raise DocumentError("This deployment has no protected workspace.", status_code=403)
        if not access.check(settings, request.headers, request.client.host if request.client else None):
            raise DocumentError("Enter the workspace access code.", status_code=401)
        return {
            "authorized": True,
            "uploads": True,
            "workspace_keys": {provider: bool(settings.admin_key_for(provider)) for provider in ("gemini", "openrouter")},
        }

    @app.get("/")
    def index(request: Request):
        return templates.TemplateResponse(
            request,
            "index.html",
            {"disclaimer": settings.disclaimer, "app_name": settings.app_name, "tagline": "Legal Intelligence. Delivered with Clarity."},
        )

    return app


def _seed_samples(ctx: AppContext) -> None:
    for spec in SAMPLE_SPECS:
        path = ctx.settings.sample_dir / spec["filename"]
        if not path.exists():
            continue
        ingest_bytes(
            ctx.repo,
            ctx.settings,
            data=path.read_bytes(),
            filename=spec["filename"],
            document_id=spec["id"],
            synthetic=True,
            source="bundle",
        )


app = create_app()
