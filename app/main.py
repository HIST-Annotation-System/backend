from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings
from app.core.constants import API_PREFIX
from app.core.logging import configure_logging
from app.dependencies.resources import MAX_REQUESTS_IN_PROGRESS, AppResources, build_resources
from app.dependencies.services import recover_background_work
from app.exceptions.errors import register_exception_handlers
from app.middleware.concurrency_limit import ConcurrencyLimitMiddleware
from app.middleware.request_logging import RequestLoggingMiddleware
from app.routers import (
    auth,
    cell_types,
    hotspots,
    organizations,
    priority_weights,
    slides,
    stats,
    storage,
    tags,
    upload,
    users,
)


def create_app(
    settings: Settings | None = None, build: Callable[[Settings], AppResources] = build_resources
) -> FastAPI:
    """The app; run it with `uvicorn --factory app.main:create_app`. Tests pass their own settings and resources."""
    settings = settings or get_settings()
    configure_logging(settings.LOG_LEVEL)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # Infrastructure only: no slide is opened or selected at startup.
        resources = build(settings)
        recover_background_work(resources)
        app.state.resources = resources
        try:
            yield
        finally:
            resources.close()

    app = FastAPI(
        title="WSI annotation API",
        openapi_url=f"{API_PREFIX}/openapi.json",
        lifespan=lifespan,
    )

    # Innermost, so a request turned away as busy is still logged and gets CORS headers.
    app.add_middleware(ConcurrencyLimitMiddleware, limit=MAX_REQUESTS_IN_PROGRESS)
    app.add_middleware(RequestLoggingMiddleware)

    if settings.BACKEND_CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[str(origin).rstrip("/") for origin in settings.BACKEND_CORS_ORIGINS],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_exception_handlers(app)

    app.include_router(auth.router, prefix=f"{API_PREFIX}/auth", tags=["Auth"])
    app.include_router(organizations.router, prefix=f"{API_PREFIX}/organizations", tags=["Organizations"])
    app.include_router(users.router, prefix=f"{API_PREFIX}/users", tags=["Users"])
    app.include_router(upload.router, prefix=f"{API_PREFIX}/upload", tags=["Upload"])
    app.include_router(slides.router, prefix=f"{API_PREFIX}/slides", tags=["Slides"])
    app.include_router(cell_types.router, prefix=f"{API_PREFIX}/cell-types", tags=["Cell Types"])
    app.include_router(hotspots.router, prefix=API_PREFIX, tags=["Hotspots"])
    app.include_router(tags.router, prefix=f"{API_PREFIX}/tags", tags=["Tags"])
    app.include_router(priority_weights.router, prefix=f"{API_PREFIX}/priority-weights", tags=["Priority weights"])
    app.include_router(stats.router, prefix=f"{API_PREFIX}/stats", tags=["Stats"])
    app.include_router(storage.router, prefix=f"{API_PREFIX}/storage", tags=["Storage"])

    # /health for the host's own checks; the API path is the one CloudFront forwards, for the deploy's smoke test.
    @app.get("/health", tags=["Health"])
    @app.get(f"{API_PREFIX}/health", tags=["Health"])
    def health_check() -> dict[str, str]:
        return {"status": "ok", "environment": settings.ENVIRONMENT, "version": settings.GIT_SHA}

    return app
