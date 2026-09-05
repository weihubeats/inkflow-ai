"""GitHub 热点搜集 API：查看热榜 / 触发收集 / 一键转生成任务。"""
from fastapi import APIRouter

from app.core.utils import to_iso
from app.services import trending

router = APIRouter()


def _repo_dict(r) -> dict:
    return {
        "id": r.id,
        "date": r.date,
        "rank": r.rank,
        "owner": r.owner,
        "repo": r.repo,
        "url": r.url,
        "language": r.language,
        "stars": r.stars,
        "stars_today": r.stars_today,
        "forks": r.forks,
        "github_description": r.github_description,
        "ai_summary": r.ai_summary,
        "created_at": to_iso(r.created_at),
    }


@router.get("/trending")
def get_trending(date: str | None = None):
    data = trending.list_repos(date=date)
    return {
        "date": data["date"],
        "state": trending.collect_state(),
        "repos": [_repo_dict(r) for r in data["repos"]],
    }


@router.post("/trending/collect")
def collect_trending():
    date = trending.collect_trending()
    return {"ok": True, "date": date, "state": trending.collect_state()}


@router.post("/trending/{repo_id}/to-job")
def trending_to_job(repo_id: int):
    job_id = trending.repo_to_job(repo_id)
    return {"id": job_id}
