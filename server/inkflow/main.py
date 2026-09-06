"""应用工厂：API 路由 + 静态资源 + SPA 托管。"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from inkflow.api import jobs as jobs_api
from inkflow.api import ai_media as ai_media_api
from inkflow.api import articles as articles_api
from inkflow.api import images as images_api
from inkflow.api import meta, settings as settings_api, stats as stats_api, style as style_api, trending as trending_api
from inkflow.core.config import BASE_DIR, settings
from inkflow.core.errors import AppError, app_error_handler, unhandled_error_handler, value_error_handler
from inkflow.db import dispose_engine, init_db
from inkflow.services.queue import recover_stale_jobs
from inkflow.services.seed import seed_defaults

logger = logging.getLogger(__name__)

FRONTEND_DIST = BASE_DIR / "web" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    seed_defaults()
    recover_stale_jobs()
    yield
    dispose_engine()


def create_app() -> FastAPI:
    settings.ensure_paths()
    app = FastAPI(title="InkFlow · AI 自媒体工场", lifespan=lifespan)

    # --- API ---
    for router in (meta.router, stats_api.router, jobs_api.router, ai_media_api.router, articles_api.router, images_api.router, style_api.router, settings_api.router, trending_api.router):
        app.include_router(router, prefix="/api/v1")

    @app.get("/api/v1/health", include_in_schema=False)
    def health():
        return {"ok": True}

    # --- 错误信封 ---
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(ValueError, value_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)

    # --- 素材图片 ---
    app.mount("/images", StaticFiles(directory=str(settings.IMAGE_DIR)), name="images")

    # --- 前端 SPA（web/dist 构建产物；开发态由 Vite dev server 代理 /api） ---
    if FRONTEND_DIST.is_dir():
        assets = FRONTEND_DIST / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            candidate = (FRONTEND_DIST / full_path).resolve()
            if full_path and candidate.is_file() and str(candidate).startswith(str(FRONTEND_DIST.resolve())):
                return FileResponse(candidate)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """请求体校验错误转成统一 {detail} 信封。"""
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    msg = first.get("msg", "请求参数错误")
    return JSONResponse({"detail": f"{loc}: {msg}" if loc else msg}, status_code=422)


app = create_app()
