"""/api/v1/meta：前端与后端共享的常量（分类、来源类型、任务步骤、模式）+ 渲染工具。"""
from fastapi import APIRouter
from pydantic import BaseModel

from inkflow.core.constants import (
    ARTICLE_CATEGORIES,
    GENERATION_MODES,
    JOB_STEPS,
    SOURCE_TYPES,
)
from inkflow.services.pipeline.assemble import markdown_to_wechat_html

router = APIRouter()


class RenderWechatRequest(BaseModel):
    content: str


@router.post("/render/wechat")
def render_wechat(body: RenderWechatRequest):
    """Markdown → 公众号内联样式 HTML（预览与「复制到公众号」共用，保证与保存结果一致）。"""
    return {"html": markdown_to_wechat_html(body.content)}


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
