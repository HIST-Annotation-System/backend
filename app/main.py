from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.logging import configure_logging
from app.dependencies.resources import MAX_REQUESTS_IN_PROGRESS, build_resources
from app.exceptions.errors import register_exception_handlers
from app.middleware.concurrency_limit import ConcurrencyLimitMiddleware
from app.middleware.request_logging import RequestLoggingMiddleware
from app.routers import (
    auth,
    categories,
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
from app.services.hotspots import fail_interrupted_batches
from app.services.slide_ingest import fail_interrupted_ingests

configure_logging(settings.LOG_LEVEL)


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # Infrastructure only: no slide is opened or selected at startup.
        resources = build_resources(settings)
        fail_interrupted_ingests(resources.session_factory)
        fail_interrupted_batches(resources.session_factory)
        app.state.resources = resources
        try:
            yield
        finally:
            resources.close()

    app = FastAPI(
        title=settings.PROJECT_NAME,
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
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

    app.include_router(auth.router, prefix=f"{settings.API_V1_STR}/auth", tags=["Auth"])
    app.include_router(organizations.router, prefix=f"{settings.API_V1_STR}/organizations", tags=["Organizations"])
    app.include_router(users.router, prefix=f"{settings.API_V1_STR}/users", tags=["Users"])
    app.include_router(categories.router, prefix=f"{settings.API_V1_STR}/categories", tags=["Categories"])
    app.include_router(upload.router, prefix=f"{settings.API_V1_STR}/upload", tags=["Upload"])
    app.include_router(slides.router, prefix=f"{settings.API_V1_STR}/slides", tags=["Slides"])
    app.include_router(storage.router, prefix=f"{settings.API_V1_STR}/storage", tags=["Storage"])
    app.include_router(cell_types.router, prefix=f"{settings.API_V1_STR}/cell-types", tags=["Cell Types"])
    app.include_router(hotspots.router, prefix=settings.API_V1_STR, tags=["Hotspots"])
    app.include_router(tags.router, prefix=f"{settings.API_V1_STR}/tags", tags=["Tags"])
    app.include_router(
        priority_weights.router, prefix=f"{settings.API_V1_STR}/priority-weights", tags=["Priority weights"]
    )
    app.include_router(stats.router, prefix=f"{settings.API_V1_STR}/stats", tags=["Stats"])

    # /health for the host's own checks; the API path is the one CloudFront forwards, for the deploy's smoke test.
    @app.get("/health", tags=["Health"])
    @app.get(f"{settings.API_V1_STR}/health", tags=["Health"])
    def health_check() -> dict[str, str]:
        return {"status": "ok", "environment": settings.ENVIRONMENT, "version": settings.GIT_SHA}

    return app


app = create_app()
