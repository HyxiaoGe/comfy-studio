from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.database import init_db
from app.modules.face_swap.router import router as face_swap_router
from app.modules.registry import list_registered_modules, register_all_module_handlers
from app.modules.universe.router import router as universe_router
from app.platform.gallery import router as gallery_router
from app.platform.identities import router as identities_router
from app.platform.media import router as media_router
from app.platform.privacy import router as privacy_router
from app.platform.providers import router as providers_router
from app.platform.settings import router as settings_router
from app.platform.tasks import router as tasks_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    await init_db()
    register_all_module_handlers()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Comfy Studio V3 Platform API",
        version="3.0.0",
        description="Unified AI Visual Creation Studio: Shared Platform Core + Pluggable Workshops",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["health"])
    @app.get("/api/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "version": "3.0.0"}

    @app.get("/api/v1/modules", tags=["modules"])
    async def get_modules_catalog() -> dict[str, Any]:
        return {"modules": list_registered_modules()}

    app.include_router(settings_router, prefix="/api/v1/platform")
    app.include_router(providers_router, prefix="/api/v1/platform")
    app.include_router(media_router, prefix="/api/v1/platform")
    app.include_router(gallery_router, prefix="/api/v1/platform")
    app.include_router(identities_router, prefix="/api/v1/platform")
    app.include_router(tasks_router, prefix="/api/v1/platform")
    app.include_router(privacy_router, prefix="/api/v1/platform")

    app.include_router(face_swap_router, prefix="/api/v1/modules")
    app.include_router(universe_router, prefix="/api/v1/modules")
    return app


app = create_app()
