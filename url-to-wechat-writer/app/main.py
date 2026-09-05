from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR, settings
from app.database import init_db, dispose_engine
from app.services.queue import recover_stale_jobs
from app.api.routes_pages import router as pages_router
from app.api.routes_jobs import router as jobs_router
from app.api.routes_articles import router as articles_router
from app.api.routes_settings import router as settings_router
from app.api.routes_ai_config import router as ai_config_router
from app.api.routes_evolution import router as evolution_router
from app.api.routes_prompts import router as prompts_router
from app.api.routes_style_import import router as style_import_router
from app.api.routes_trending import router as trending_router
from scripts.seed import seed as seed_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_db()
    recover_stale_jobs()
    yield
    dispose_engine()


app = FastAPI(title="URL to WeChat Writer", lifespan=lifespan)

app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")
app.mount("/images", StaticFiles(directory=str(settings.IMAGE_DIR)), name="images")
templates = Jinja2Templates(directory=BASE_DIR / "app" / "templates")

app.include_router(pages_router)
app.include_router(jobs_router)
app.include_router(articles_router)
app.include_router(settings_router)
app.include_router(ai_config_router)
app.include_router(evolution_router)
app.include_router(prompts_router)
app.include_router(style_import_router)
app.include_router(trending_router)


def get_app() -> FastAPI:
    return app
