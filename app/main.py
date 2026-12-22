"""本地 FastAPI 服务装配。

本地优先（local-first）：只监听 127.0.0.1，读本地固定 SQLite 库，
前端页面从这里取数据。不面向公网，无鉴权。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.routers import crawl, license as license_router, meta, settings, shows, sources
from app.services.crawl_jobs import shutdown_job_manager
from app.services.license_client import LicenseLockedError, get_license_client
from app.services.remote_client import RemoteCloudError


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await shutdown_job_manager()


app = FastAPI(
    title="daxicrawler local API",
    description="本地演出数据查询与导出（local-first，仅监听 127.0.0.1）",
    version=__version__,
    lifespan=lifespan,
)

# 前端两种来源：
#   - 开发期 Vite dev server（5173），走代理
#   - Tauri 打包后 webview：origin 因平台而异
#       macOS/Linux → tauri://localhost
#       Windows     → http://tauri.localhost
# 仅本机使用，放开这几个固定 origin 即可，不面向公网。
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "tauri://localhost",
        "http://tauri.localhost",
    ],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


_LICENSE_EXEMPT_PREFIXES = ("/api/health", "/api/license")


@app.middleware("http")
async def _license_gate_middleware(request: Request, call_next):
    path = request.url.path
    if (
        request.method != "OPTIONS"
        and path.startswith("/api/")
        and not path.startswith(_LICENSE_EXEMPT_PREFIXES)
    ):
        client = get_license_client()
        if client.is_license_required() and not client.is_unlocked():
            st = client.status(auto_verify=False)
            return JSONResponse(
                status_code=403,
                content={
                    "code": "LICENSE_REQUIRED",
                    "detail": st.get("last_error") or "请先使用有效授权密钥完成本机联网解锁",
                },
            )
    return await call_next(request)


@app.exception_handler(LicenseLockedError)
async def _license_locked_handler(_request: Request, exc: LicenseLockedError):
    return JSONResponse(
        status_code=403,
        content={"code": "LICENSE_REQUIRED", "detail": str(exc)},
    )


@app.exception_handler(RemoteCloudError)
async def _remote_cloud_error_handler(_request: Request, exc: RemoteCloudError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc)},
    )


app.include_router(license_router.router)
app.include_router(shows.router)
app.include_router(crawl.router)
app.include_router(settings.router)
app.include_router(sources.router)
app.include_router(meta.router)
