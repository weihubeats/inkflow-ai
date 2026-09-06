"""首页统计 API：各模块计数 + 最近任务聚合。"""
from fastapi import APIRouter

from inkflow.services import stats

router = APIRouter()


@router.get("/stats/overview")
def overview():
    return stats.overview()
