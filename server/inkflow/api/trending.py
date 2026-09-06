"""热点搜集 API：来源目录 / 榜单条目 / 触发采集 / 一键转生成任务。"""
from fastapi import APIRouter
from pydantic import BaseModel

from inkflow.core.utils import to_iso
from inkflow.services import trending

router = APIRouter()


class CollectRequest(BaseModel):
    source: str = "__all__"  # 具体来源 key，或 __all__ = 全部启用来源


def _item_dict(r) -> dict:
    return {
        "id": r.id,
        "date": r.date,
        "source_key": r.source_key,
        "rank": r.rank,
        "title": r.title,
        "url": r.url,
        "description": r.description,
        "ai_summary": r.ai_summary,
        "extra": r.extra_json or {},
        "created_at": to_iso(r.created_at),
    }


@router.get("/trending/sources")
def list_sources():
    data = trending.list_sources()
    return {"sources": data["sources"], "categories": data["categories"], "states": trending.collect_states()}


@router.get("/trending/items")
def list_items(source: str, date: str | None = None, limit: int = 20, offset: int = 0,
               kind: str | None = None):
    limit = min(max(limit, 1), 500)
    offset = max(offset, 0)
    data = trending.list_items(source_key=source, date=date, limit=limit, offset=offset, kind=kind)
    return {"source": source, "date": data["date"], "total": data["total"],
            "kind_counts": data.get("kind_counts", {}),
            "items": [_item_dict(r) for r in data["items"]]}


@router.post("/trending/collect")
def collect(body: CollectRequest):
    date = trending.collect_trending(body.source)
    return {"ok": True, "date": date, "states": trending.collect_states()}


@router.post("/trending/{item_id}/to-job")
def trending_to_job(item_id: int):
    return {"id": trending.item_to_job(item_id)}
