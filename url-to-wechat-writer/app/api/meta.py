"""/api/v1/meta：前端与后端共享的常量（分类、来源类型、任务步骤、模式）。"""
from fastapi import APIRouter

from app.core.constants import (
    ARTICLE_CATEGORIES,
    GENERATION_MODES,
    JOB_STEPS,
    SOURCE_TYPES,
)

router = APIRouter()


@router.get("/meta")
def meta():
    return {
        "categories": [
            {"key": key, "label": label, "description": description}
            for key, (label, description) in ARTICLE_CATEGORIES.items()
        ],
        "source_types": [{"key": key, "label": label} for key, label in SOURCE_TYPES.items()],
        "generation_modes": [{"key": key, "label": label} for key, label in GENERATION_MODES.items()],
        "job_steps": [{"key": key, "label": label, "pct": pct} for key, label, pct in JOB_STEPS],
    }
