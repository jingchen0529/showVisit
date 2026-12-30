"""大麦/票务采集平台中央后端入口（PostgreSQL + RBAC + 一机一密授权 + 云端演出/城市库）。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from server.config import get_settings
from server.db import get_db_manager
from server.responses import vben_error
from server.routers import (
    admin_auth,
    admin_captcha,
    admin_cities,
    admin_crawl_runs,
    admin_dashboard,
    admin_licenses,
    admin_platforms,
    admin_releases,
    admin_settings,
    admin_shows,
    admin_system,
    client_data,
    client_config,
    client_license,
    migrations,
    releases_public,
)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    get_db_manager().init_and_seed()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Daxi Central Cloud Server",
        version="2.0.0",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def _http_exception_handler(
        request: Request, exc: HTTPException
    ) -> JSONResponse:
        # 后台管理路由统一返回 vue-vben-admin v5 规范错误结构；
        # 桌面端 /api/client/* 保持标准 FastAPI {"detail": ...} 契约。
        if request.url.path.startswith("/api/admin"):
            return vben_error(
                str(exc.detail),
                code=exc.status_code,
                status_code=exc.status_code,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "daxi-central-server"}

    app.include_router(admin_auth.router)
    app.include_router(admin_captcha.router)
    app.include_router(admin_dashboard.router)
    app.include_router(admin_system.router)
    app.include_router(admin_licenses.router)
    app.include_router(admin_platforms.router)
    app.include_router(admin_releases.router)
    app.include_router(admin_settings.router)
    app.include_router(admin_shows.router)
    app.include_router(admin_crawl_runs.router)
    app.include_router(admin_cities.router)
    app.include_router(releases_public.router)
    app.include_router(client_license.router)
    app.include_router(client_data.router)
    app.include_router(migrations.router)
    app.include_router(client_config.router)
    return app


app = create_app()
