"""Point d'entrée minimaliste de l'API FastAPI Social Publisher (architecture SOLID)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .core.exceptions import ConfigurationError, ExternalServiceError, MediaValidationError
from .routers import facebook, system, tiktok
from .services.jobs import PublishJobStore


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Gère le cycle de vie du pool HTTP partagé et des jobs asynchrones."""
    # Ressources créées une seule fois au démarrage et fermées proprement à l'arrêt
    job_store = PublishJobStore()
    app.state.job_store = job_store
    async with httpx.AsyncClient() as http_client:
        app.state.http_client = http_client
        try:
            yield
        finally:
            await job_store.shutdown()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Social Publisher API",
        version="0.3.0",
        lifespan=lifespan,
    )

    # Traduction centralisée des exceptions métier en codes HTTP cohérents
    @app.exception_handler(MediaValidationError)
    async def handle_media_error(_: Request, exc: MediaValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(ConfigurationError)
    async def handle_config_error(_: Request, exc: ConfigurationError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(ExternalServiceError)
    async def handle_external_error(_: Request, exc: ExternalServiceError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    # Enregistrement des groupes de routes (system public, tiktok & facebook protégés)
    app.include_router(system.router)
    app.include_router(tiktok.router)
    app.include_router(facebook.router)
    return app


app = create_app()
