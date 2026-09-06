"""任务 API：列表 / 详情 / 创建 / 取消 / 重试 / 重新生成 / 选标题 / 重写 / 终稿 / 反馈。"""
from fastapi import APIRouter

from inkflow.api.schemas import (
    CreateJobRequest,
    FeedbackRequest,
    PriorityRequest,
    RewriteSectionRequest,
    RetryJobRequest,
    SaveFinalRequest,
    SelectTitleRequest,
    SetCoverRequest,
)
from inkflow.models import JobStatus
from inkflow.services import jobs as job_service
from inkflow.services.queue import cancel_job, set_job_priority
from inkflow.services.style.feedback import save_feedback

router = APIRouter()


@router.get("/jobs")
def list_jobs(limit: int = 50, offset: int = 0, status: str | None = None):
    if status and status not in [s.value for s in JobStatus]:
        raise ValueError(f"未知状态：{status}")
    return job_service.list_jobs(limit=limit, offset=offset, status=status)


@router.post("/jobs")
def create_job(body: CreateJobRequest):
    job_id = job_service.create_job(
        url=body.url,
        user_requirements=body.user_requirements or None,
        source_text_override=body.source_text_override or None,
        generation_mode=body.generation_mode,
    )
    return {"id": job_id}


@router.get("/jobs/{job_id}")
def job_detail(job_id: int):
    return job_service.get_job_detail(job_id)


@router.delete("/jobs/{job_id}")
def delete_job(job_id: int):
    job_service.delete_job(job_id)
    return {"ok": True}


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: int, body: RetryJobRequest):
    job_service.retry_job(job_id, source_text_override=body.source_text_override or None)
    return {"ok": True}


@router.post("/jobs/{job_id}/regenerate")
def regenerate_job(job_id: int):
    job_service.regenerate_job(job_id)
    return {"ok": True}


@router.post("/jobs/{job_id}/cancel")
def cancel_job_endpoint(job_id: int):
    return {"status": cancel_job(job_id)}


@router.post("/jobs/{job_id}/export")
def export_job(job_id: int):
    from inkflow.services.pipeline.export import export_article

    path = export_article(job_id)
    return {"ok": True, "path": path}


@router.post("/jobs/{job_id}/priority")
def update_priority(job_id: int, body: PriorityRequest):
    return {"priority": set_job_priority(job_id, body.priority)}


@router.put("/jobs/{job_id}/title")
def select_title(job_id: int, body: SelectTitleRequest):
    job_service.select_title(job_id, body.title_id)
    return {"ok": True}


@router.put("/jobs/{job_id}/cover")
def set_cover(job_id: int, body: SetCoverRequest):
    job_service.set_job_cover(job_id, body.web_path)
    return {"ok": True}


@router.post("/jobs/{job_id}/rewrite")
def rewrite_section(job_id: int, body: RewriteSectionRequest):
    return job_service.rewrite_section(job_id, body.section_id, body.instruction)


@router.post("/jobs/{job_id}/deai")
def deai_rewrite(job_id: int):
    """手动对创作模式草稿跑一遍「去 AI 味」审查改写。"""
    return job_service.deai_rewrite(job_id)


@router.put("/jobs/{job_id}/content")
def save_final(job_id: int, body: SaveFinalRequest):
    job_service.save_final_content(job_id, body.content, body.selected_title_id)
    return {"ok": True}


@router.post("/jobs/{job_id}/feedback")
def submit_feedback(job_id: int, body: FeedbackRequest):
    fb = save_feedback(
        job_id,
        rating=body.rating,
        comment=body.comment,
        final_content=body.content,
        selected_title_id=body.selected_title_id,
    )
    return {"id": fb.id, "diff": fb.diff_json}
