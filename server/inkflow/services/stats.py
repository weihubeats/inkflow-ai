"""首页统计：各模块计数 + 最近任务，一次调用聚合，避免前端调 6 个列表接口。"""
from sqlmodel import col, select

from inkflow.core.config import settings
from inkflow.core.utils import to_iso
from inkflow.db import get_session
from inkflow.models import (
    AiMedia,
    Feedback,
    GenerationJob,
    ImageAsset,
    Source,
    StyleRule,
    TrendingItem,
    UserArticle,
)


def _count(session, model, *clauses) -> int:
    query = select(model)
    for c in clauses:
        query = query.where(c)
    return len(session.exec(query).all())


def overview() -> dict:
    """首页一眼看板的数据。"""
    from inkflow.services.trending import trending_date

    session = get_session()
    try:
        statuses = ("queued", "processing", "done", "failed", "cancelled")
        by_status = {s: _count(session, GenerationJob, GenerationJob.status == s) for s in statuses}
        recent_rows = session.exec(
            select(GenerationJob, Source).join(Source)
            .order_by(col(GenerationJob.id).desc()).limit(5)
        ).all()
        recent = [{
            "id": job.id,
            "url": source.url,
            "source_type": source.source_type,
            "status": job.status,
            "created_at": to_iso(job.created_at),
        } for job, source in recent_rows]

        out_dir = settings.ARTICLE_OUTPUT_DIR
        exported = len(list(out_dir.glob("*.md"))) if out_dir.is_dir() else 0

        return {
            "jobs": {"total": sum(by_status.values()), "by_status": by_status, "recent": recent},
            "articles": {"exported": exported},
            "images": {"total": _count(session, ImageAsset)},
            "ai_media": {"total": _count(session, AiMedia)},
            "trending": {"today": _count(session, TrendingItem, TrendingItem.date == trending_date())},
            "style": {
                "rules_total": _count(session, StyleRule),
                "rules_enabled": _count(session, StyleRule, StyleRule.enabled.is_(True)),
                "corpus": _count(session, UserArticle),
                "feedback": _count(session, Feedback),
            },
        }
    finally:
        session.close()
