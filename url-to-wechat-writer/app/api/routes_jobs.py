from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, col, select

from app.api.deps import get_db
from app.models import (
    GenerationJob,
    GenerationVersion,
    Source,
    TitleCandidate,
)
from app.services.export_service import export_article
from app.services.generator import rewrite_section, save_final_content
from app.services.job_service import create_job as _create_job
from app.services.job_service import delete_job, regenerate_job, retry_job
from app.services.queue import cancel_job as _cancel_job
from app.services.queue import set_job_priority
from app.utils import to_iso

router = APIRouter()


async def _form_or_query(request: Request) -> dict:
    """htmx/浏览器表单 POST 参数在 body（application/x-www-form-urlencoded），
    同时兼容把参数放 query string 的调用。"""
    form = await request.form()
    params = {k: v for k, v in form.items()}
    for k, v in request.query_params.items():
        params.setdefault(k, v)
    return params


def _get_job_and_related(job_id: int, session: Session) -> dict:
    job = session.get(GenerationJob, job_id)
    if not job:
        raise ValueError(f"Job {job_id} not found")
    source = session.get(Source, job.source_id)
    titles = session.exec(
        select(TitleCandidate).where(TitleCandidate.job_id == job_id).order_by(col(TitleCandidate.score).desc())
    ).all()
    versions = session.exec(
        select(GenerationVersion).where(GenerationVersion.job_id == job_id).order_by(col(GenerationVersion.id).desc())
    ).all()
    return {
        "job": job, "source": source, "titles": titles, "versions": versions,
    }


@router.post("/jobs", response_model=None)
def create_job_endpoint(
    url: str = Form(...),
    user_requirements: str = Form(""),
    source_text_override: str = Form(""),
    generation_mode: str = Form("faithful"),
):
    job_id = _create_job(
        url=url,
        user_requirements=user_requirements or None,
        source_text_override=source_text_override or None,
        generation_mode=generation_mode or "faithful",
    )
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/retry")
def retry_job_endpoint(
    job_id: int,
    source_text_override: str = Form(""),
):
    retry_job(job_id, source_text_override=source_text_override or None)
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/regenerate")
def regenerate_job_endpoint(job_id: int):
    try:
        regenerate_job(job_id)
    except ValueError:
        pass
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/cancel")
def cancel_job_endpoint(job_id: int):
    _cancel_job(job_id)
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/export")
def export_job_endpoint(job_id: int):
    try:
        export_article(job_id)
    except ValueError:
        pass
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/priority")
def set_priority_endpoint(job_id: int, priority: int = Form(0)):
    set_job_priority(job_id, priority)
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/select-title")
async def select_title_endpoint(job_id: int, request: Request, session: Session = Depends(get_db)):
    params = await _form_or_query(request)
    try:
        title_id = int(params.get("title_id", 0) or 0)
    except (TypeError, ValueError):
        title_id = 0
    job = session.get(GenerationJob, job_id)
    if job and title_id:
        job.selected_title_id = title_id
        tc = session.get(TitleCandidate, title_id)
        if tc:
            tc.selected = True
            session.add(job)
            session.add(tc)
            session.commit()
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/rewrite-section")
async def rewrite_section_endpoint(job_id: int, request: Request):
    params = await _form_or_query(request)
    section_id = params.get("section_id", "")
    instruction = params.get("instruction", "")
    if not section_id or not instruction:
        return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)
    rewrite_section(job_id, section_id, instruction)
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/save-final")
async def save_final_endpoint(job_id: int, request: Request):
    params = await _form_or_query(request)
    final_content = params.get("final_content", "")
    selected_title_id = params.get("selected_title_id")
    if selected_title_id:
        save_final_content(job_id, final_content, int(selected_title_id))
    else:
        save_final_content(job_id, final_content, None)
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.post("/jobs/{job_id}/feedback")
async def feedback_endpoint(job_id: int, request: Request):
    from app.services.feedback_service import save_feedback
    params = await _form_or_query(request)
    try:
        rating = int(params.get("rating", 0))
    except (TypeError, ValueError):
        rating = 0
    comment = params.get("comment", "")
    final_content = params.get("final_content", "")
    try:
        selected_title_id = int(params.get("selected_title_id", 0) or 0)
    except (TypeError, ValueError):
        selected_title_id = 0
    save_feedback(job_id, rating, comment, final_content, selected_title_id or None)
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


# API endpoints
@router.get("/api/jobs")
def list_jobs_api(request: Request, session: Session = Depends(get_db)):
    rows = session.exec(
        select(GenerationJob, Source).join(Source).order_by(col(GenerationJob.id).desc()).limit(50)
    ).all()
    result = []
    for job, source in rows:
        result.append({
            "id": job.id,
            "url": source.url,
            "source_type": source.source_type,
            "status": job.status,
            "error_message": job.error_message,
            "rating": job.rating,
            "priority": job.priority,
            "created_at": to_iso(job.created_at),
            "progress": job.progress_json or {},
        })
    return result


@router.get("/api/jobs/{job_id}")
def job_api(job_id: int, session: Session = Depends(get_db)):
    info = _get_job_and_related(job_id, session)
    return info["job"]


@router.delete("/api/jobs/{job_id}")
def delete_job_api(job_id: int):
    from fastapi.responses import JSONResponse

    try:
        delete_job(job_id)
        return {"ok": True}
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"删除失败：{e}"}, status_code=500)
