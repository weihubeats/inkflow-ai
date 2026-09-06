"""任务生命周期：创建 / 删除 / 重试 / 重新生成 / 选标题 / 段落重写 / 保存终稿。"""
import logging

from sqlmodel import col, select

from inkflow.core.errors import NotFoundError
from inkflow.core.utils import utcnow
from inkflow.db import get_session
from inkflow.models import (
    Feedback,
    FetchStatus,
    GenerationJob,
    GenerationVersion,
    JobStatus,
    ParsedContent,
    Source,
    TitleCandidate,
    VersionType,
)
from inkflow.services.llm import get_llm_provider
from inkflow.services.pipeline.assemble import (
    assemble_sections,
    ensure_source_link,
    insert_images_after_intro,
    markdown_to_wechat_html,
    normalize_article,
)
from inkflow.services.pipeline.export import export_article, remove_exported_article
from inkflow.services.pipeline.generate import GenerationStages, StageRecorder
from inkflow.services.pipeline.runner import update_job_progress
from inkflow.services.pipeline.urls import detect_source_type, is_safe_url, normalize_url, url_hash
from inkflow.services.queue import enqueue

logger = logging.getLogger(__name__)


def create_job(url: str, user_requirements: str | None = None, source_text_override: str | None = None,
               generation_mode: str = "creative") -> int:
    normalized = normalize_url(url)
    if not is_safe_url(normalized):
        raise ValueError(f"不安全的 URL：{url}")

    session = get_session()
    try:
        source_type = detect_source_type(normalized)
        hash_val = url_hash(normalized)

        existing = session.exec(select(Source).where(Source.url_hash == hash_val)).first()
        if existing:
            source = existing
        else:
            source = Source(
                url=normalized,
                url_hash=hash_val,
                source_type=source_type,
                fetch_status=FetchStatus.pending.value,
                metadata_json={"source_type": source_type},
            )
            session.add(source)
            session.commit()

        if source_type == "twitter" and not source_text_override:
            source.fetch_status = FetchStatus.manual_required.value
            source.error_message = "链接需要手动粘贴正文"
            session.add(source)
            session.commit()

        job = GenerationJob(
            source_id=source.id,
            status=JobStatus.queued.value,
            user_requirements=user_requirements,
            source_text_override=source_text_override,
            generation_mode=generation_mode or "creative",
        )
        session.add(job)
        session.commit()
        job_id = job.id
    finally:
        session.close()

    logger.info("Created job %d for URL %s (source_type=%s)", job_id, url, source_type)
    enqueue(job_id)
    return job_id


def delete_job(job_id: int) -> None:
    """删除任务及其关联行；当没有其它任务引用同一来源时，来源与解析内容一并删除。"""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        source_id = job.source_id

        remove_exported_article(job)

        for model in (TitleCandidate, GenerationVersion, Feedback):
            for row in session.exec(select(model).where(model.job_id == job_id)).all():
                session.delete(row)
        session.delete(job)
        session.flush()

        shared = session.exec(select(GenerationJob).where(GenerationJob.source_id == source_id)).first()
        if not shared:
            source = session.get(Source, source_id)
            if source:
                for parsed in session.exec(select(ParsedContent).where(ParsedContent.source_id == source_id)).all():
                    session.delete(parsed)
                session.delete(source)
        session.commit()
        logger.info("Deleted job %d (source_id=%s)", job_id, source_id)
    finally:
        session.close()


def retry_job(job_id: int, source_text_override: str | None = None) -> int:
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        job.status = JobStatus.queued.value
        job.error_message = None
        job.progress_json = {}
        if source_text_override:
            job.source_text_override = source_text_override
            session.get(Source, job.source_id).fetch_status = FetchStatus.pending.value
        session.add(job)
        session.commit()
    finally:
        session.close()
    enqueue(job_id)
    return job_id


def regenerate_job(job_id: int) -> int:
    """清空全部生成产物，从同一来源重跑整条管线。"""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        if job.status in (JobStatus.queued.value, JobStatus.processing.value):
            raise ValueError("任务正在处理中，无法重新生成")

        job.status = JobStatus.queued.value
        job.error_message = None
        job.progress_json = {}
        job.understand_json = {}
        job.outline_json = []
        job.sections_json = []
        job.article_markdown = None
        job.article_html = None
        job.summary = None
        job.selected_title_id = None
        job.final_content = None
        job.rating = None
        job.feedback_comment = None
        session.add(job)

        for tc in session.exec(select(TitleCandidate).where(TitleCandidate.job_id == job_id)).all():
            session.delete(tc)

        session.commit()
    finally:
        session.close()
    logger.info("Job %d regenerating from source", job_id)
    enqueue(job_id)
    return job_id


def select_title(job_id: int, title_id: int) -> None:
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        tc = session.get(TitleCandidate, title_id)
        if not tc or tc.job_id != job_id:
            raise NotFoundError(f"标题候选 {title_id} 不存在")
        job.selected_title_id = title_id
        tc.selected = True
        session.add(job)
        session.add(tc)
        session.commit()
    finally:
        session.close()


def set_job_cover(job_id: int, web_path: str | None) -> None:
    """设置/清除任务封面（必须是图片库图片的 web_path）。"""
    from inkflow.services.image_library import resolve_library_file

    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        cleaned = (web_path or "").strip() or None
        if cleaned and not resolve_library_file(cleaned):
            raise ValueError("封面图片不存在，请从图片库中选择")
        job.cover_image = cleaned
        job.updated_at = utcnow()
        session.add(job)
        session.commit()
    finally:
        session.close()


def rewrite_section(job_id: int, section_id: str, instruction: str) -> dict:
    """按指令重写某个分段，并重新组装全文。"""
    if not section_id or not instruction:
        raise ValueError("缺少 section_id 或 instruction")
    update_job_progress(job_id, "rewriting", f"重写段落 {section_id}")
    try:
        session = get_session()
        try:
            job = session.get(GenerationJob, job_id)
            if not job:
                raise NotFoundError(f"任务 {job_id} 不存在")

            sections = job.sections_json or []
            category = (job.understand_json or {}).get("category") or ""
            target = next((s for s in sections if s.get("id") == section_id), None)
            if target is None:
                raise ValueError(f"分段 {section_id} 不存在")

            stages = GenerationStages(get_llm_provider(), StageRecorder())
            new_content = stages.rewrite(target.get("title", ""), target.get("content", ""),
                                         instruction, category)
            target["content"] = new_content

            source = session.get(Source, job.source_id) if job.source_id else None
            article_md = _assemble_job_article(job, sections, source.url if source else "")
            job.sections_json = sections
            job.article_markdown = article_md
            job.article_html = markdown_to_wechat_html(article_md)
            prompts_used = job.prompts_used_json or {}
            prompts_used.setdefault("prompts", {})["rewrite"] = stages.recorder.used.get("rewrite", "")
            prompts_used.setdefault("rendered_prompts", {})["rewrite"] = stages.recorder.rendered.get("rewrite", "")
            job.prompts_used_json = prompts_used
            job.updated_at = utcnow()
            session.add(job)
            session.add(GenerationVersion(job_id=job_id, version_type=VersionType.rewrite.value,
                                          title=article_md[:60], content=article_md))
            session.commit()
            return {"sections": sections, "article_markdown": article_md, "article_html": job.article_html}
        finally:
            session.close()
    finally:
        update_job_progress(job_id, "done", "重写完成")


def deai_rewrite(job_id: int) -> dict:
    """手动对创作模式草稿跑一遍「去 AI 味」审查改写（忠实译模式不适用）。"""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        if (job.generation_mode or "creative") == "faithful":
            raise ValueError("忠实译模式不适用去 AI 味（会破坏忠实性）")
        sections = job.sections_json or []
        target = next((s for s in sections if s.get("id") == "article-1"), None)
        if target is None:
            raise ValueError("没有可润色的正文")

        original = target.get("content", "")
        update_job_progress(job_id, "polishing", "对照 AI 味清单审查改写中")
        try:
            stages = GenerationStages(get_llm_provider(), StageRecorder())
            new_content = stages.deai(original)
        finally:
            update_job_progress(job_id, "done", "润色完成")

        target["content"] = new_content
        source = session.get(Source, job.source_id) if job.source_id else None
        article_md = _assemble_job_article(job, sections, source.url if source else "")
        job.sections_json = sections
        job.article_markdown = article_md
        job.article_html = markdown_to_wechat_html(article_md)
        prompts_used = job.prompts_used_json or {}
        prompts_used.setdefault("prompts", {})["deai"] = "deai（手动）"
        prompts_used.setdefault("rendered_prompts", {})["deai"] = stages.recorder.rendered.get("deai", "")
        job.prompts_used_json = prompts_used
        job.updated_at = utcnow()
        session.add(job)
        session.add(GenerationVersion(job_id=job_id, version_type=VersionType.rewrite.value,
                                      title=article_md[:60], content=article_md))
        session.commit()
        return {"article_markdown": article_md, "article_html": job.article_html}
    finally:
        session.close()


def _assemble_job_article(job: GenerationJob, sections: list[dict], source_url: str) -> str:
    """按生成模式重新组装全文。"""
    if (job.generation_mode or "creative") == "faithful":
        article_md = assemble_sections(sections, with_heading=False, images=job.images_json or None)
    elif sections and sections[0].get("id") == "article-1":
        article_md = insert_images_after_intro(sections[0].get("content", ""), job.images_json or [])
        article_md = normalize_article(article_md)
    else:
        article_md = assemble_sections(sections, with_heading=True, images=job.images_json or None)
    return ensure_source_link(article_md, source_url)


def save_final_content(job_id: int, final_content: str, selected_title_id: int | None) -> None:
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        job.final_content = final_content
        if selected_title_id:
            job.selected_title_id = selected_title_id
        job.updated_at = utcnow()
        session.add(job)
        if selected_title_id:
            tc = session.get(TitleCandidate, selected_title_id)
            if tc:
                tc.selected = True
                session.add(tc)
        session.add(GenerationVersion(job_id=job_id, version_type=VersionType.final.value, content=final_content))
        session.commit()
    finally:
        session.close()
    try:
        export_article(job_id)
    except Exception as e:
        logger.warning("Auto export failed for job %s after save final: %s", job_id, e)


def get_job_detail(job_id: int) -> dict:
    """任务详情序列化（任务页一次性拉全量数据）。"""
    from inkflow.core.utils import to_iso

    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        source = session.get(Source, job.source_id)
        titles = session.exec(
            select(TitleCandidate).where(TitleCandidate.job_id == job_id).order_by(col(TitleCandidate.score).desc())
        ).all()
        parsed = session.exec(
            select(ParsedContent).where(ParsedContent.source_id == job.source_id)
            .order_by(col(ParsedContent.id).desc())
        ).first()
        return {
            "id": job.id,
            "status": job.status,
            "generation_mode": job.generation_mode,
            "priority": job.priority,
            "user_requirements": job.user_requirements,
            "progress": job.progress_json or {},
            "error_message": job.error_message,
            "url": source.url if source else "",
            "source_type": source.source_type if source else "unknown",
            "source_title": parsed.title if parsed else "",
            "summary": job.summary,
            "understand": job.understand_json or {},
            "titles": [
                {"id": t.id, "text": t.text, "style": t.style, "score": t.score, "selected": t.selected}
                for t in titles
            ],
            "selected_title_id": job.selected_title_id,
            "sections": job.sections_json or [],
            "article_markdown": job.article_markdown,
            "article_html": job.article_html,
            "images": job.images_json or [],
            "cover_image": job.cover_image,
            "final_content": job.final_content,
            "rating": job.rating,
            "feedback_comment": job.feedback_comment,
            "prompts_used": job.prompts_used_json or {},
            "exported_file_path": job.exported_file_path,
            "created_at": to_iso(job.created_at),
            "updated_at": to_iso(job.updated_at),
        }
    finally:
        session.close()


def list_jobs(limit: int = 50, offset: int = 0, status: str | None = None) -> dict:
    """任务列表序列化（含分页 total）。"""
    from pathlib import Path

    from inkflow.core.utils import to_iso

    session = get_session()
    try:
        query = select(GenerationJob, Source).join(Source).order_by(col(GenerationJob.id).desc())
        count_query = select(GenerationJob)
        if status:
            query = query.where(GenerationJob.status == status)
            count_query = count_query.where(GenerationJob.status == status)
        total = len(session.exec(count_query).all())
        rows = session.exec(query.offset(offset).limit(limit)).all()
        items = []
        for job, source in rows:
            article_file = None
            if job.exported_file_path:
                p = Path(job.exported_file_path)
                if p.is_file():
                    article_file = p.name
            items.append({
                "id": job.id,
                "url": source.url,
                "source_type": source.source_type,
                "status": job.status,
                "generation_mode": job.generation_mode,
                "error_message": job.error_message,
                "rating": job.rating,
                "priority": job.priority,
                "created_at": to_iso(job.created_at),
                "progress": job.progress_json or {},
                "article_file": article_file,
            })
        return {"items": items, "total": total}
    finally:
        session.close()
