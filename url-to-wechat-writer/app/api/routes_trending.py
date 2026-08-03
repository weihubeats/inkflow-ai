from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from jinja2 import Environment, FileSystemLoader
from sqlmodel import Session, select

from app.api.deps import get_db
from app.config import BASE_DIR
from app.models import TrendingRepo
from app.services.job_service import create_job
from app.services.trending_service import _state, collect_trending, trending_date
from app.utils import format_local, to_iso

router = APIRouter()
_templates = Environment(loader=FileSystemLoader(BASE_DIR / "app" / "templates"), autoescape=True)
_templates.filters["local_time"] = format_local


def _state_out() -> dict:
    s = dict(_state)
    s["updated_at"] = to_iso(_state.get("updated_at"))
    return s


@router.get("/repos", response_class=HTMLResponse)
def repos_page(request: Request, session: Session = Depends(get_db)):
    date = trending_date()
    repos = session.exec(
        select(TrendingRepo).where(TrendingRepo.date == date).order_by(TrendingRepo.rank)
    ).all()
    return HTMLResponse(_templates.get_template("repos.html").render(
        repos=repos, date=date, state=_state_out(), request=request,
    ))


@router.get("/api/repos")
def list_repos_api(date: str | None = None, session: Session = Depends(get_db)):
    d = date or trending_date()
    repos = session.exec(
        select(TrendingRepo).where(TrendingRepo.date == d).order_by(TrendingRepo.rank)
    ).all()
    return {
        "date": d,
        "state": _state_out(),
        "repos": [r.model_dump(mode="json") for r in repos],
    }


@router.post("/api/repos/collect")
def collect_repos_endpoint():
    date = collect_trending()
    return {"ok": True, "date": date, "state": _state_out()}


@router.post("/repos/{repo_id}/to-job")
def repo_to_job_endpoint(repo_id: int, session: Session = Depends(get_db)):
    repo = session.get(TrendingRepo, repo_id)
    if not repo:
        return RedirectResponse(url="/repos", status_code=303)
    job_id = create_job(
        url=repo.url,
        generation_mode="creative",
        user_requirements=(
            f"这是一篇 GitHub 热门仓库介绍文章。仓库：{repo.owner}/{repo.repo}。"
            f"仓库官方描述：{repo.github_description or '（无）'}。"
            f"AI 摘要：{repo.ai_summary or ''}。"
            f"要求：写一篇公众号文章，介绍这个仓库是干嘛的、解决什么问题、有什么亮点、怎么快速上手使用。"
        ),
    )
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)
