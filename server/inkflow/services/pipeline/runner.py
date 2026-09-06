"""管线编排：认领任务 → 抓取 → 解析 → 配图 → 理解 → 生成 → 组装 → 导出。

各阶段的具体实现在同包其它模块；本模块只负责顺序、进度落库与取消检查点。
"""
import logging
from pathlib import Path

from sqlmodel import update

from inkflow.core.config import settings
from inkflow.core.constants import STEP_LABELS, STEP_PCTS
from inkflow.core.utils import utcnow
from inkflow.db import get_session
from inkflow.models import FetchStatus, GenerationJob, GenerationVersion, JobStatus, Source, TitleCandidate, VersionType
from inkflow.services.runtime_config import get_runtime_config_typed
from inkflow.services.pipeline.assemble import (
    assemble_sections,
    ensure_source_link,
    insert_images_after_intro,
    markdown_to_wechat_html,
    normalize_article,
)
from inkflow.services.pipeline.export import export_article
from inkflow.services.pipeline.fetch import get_fetcher
from inkflow.services.pipeline.generate import GenerationStages, PipelineCancelled, StageRecorder
from inkflow.services.pipeline.images import download_images
from inkflow.services.pipeline.parse import parse_source, parsed_to_model
from inkflow.services.llm import get_llm_provider

logger = logging.getLogger(__name__)


def update_job_progress(job_id: int, step: str, detail: str = "") -> None:
    """持久化处理步骤，任务页轮询展示。独立短会话，不影响工作线程的长事务。"""
    if step in STEP_LABELS:
        label = STEP_LABELS[step]
        pct = STEP_PCTS[step]
    else:
        step = "writing"
        label = "正在处理"
        pct = STEP_PCTS["writing"]
    session = get_session()
    try:
        session.exec(
            update(GenerationJob)
            .where(GenerationJob.id == job_id)
            .values(progress_json={"step": step, "label": label, "pct": pct, "detail": detail})
        )
        session.commit()
    except Exception:
        logger.debug("Failed to update progress for job %s", job_id, exc_info=True)
    finally:
        session.close()


def _is_cancelled(job_id: int) -> bool:
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        return job is None or job.status == JobStatus.cancelled.value
    finally:
        session.close()


def _fail_job(session, job_id: int, message: str) -> None:
    job = session.get(GenerationJob, job_id)
    if job:
        if job.status == JobStatus.cancelled.value:
            return
        job.status = JobStatus.failed.value
        job.error_message = message[:500]
        job.updated_at = utcnow()
        session.add(job)
        session.commit()
    update_job_progress(job_id, "failed", message[:200])


def process_job(job_id: int) -> None:
    """工作线程入口：完整跑一遍生成管线。"""
    session = get_session()
    logger.info("process_job called for job_id=%s", job_id)
    try:
        # 原子认领：只有 queued 状态会被置为 processing；重复入队、已取消、
        # 已处理的任务在这里被跳过
        claimed = session.exec(
            update(GenerationJob)
            .where(GenerationJob.id == job_id, GenerationJob.status == JobStatus.queued.value)
            .values(status=JobStatus.processing.value, updated_at=utcnow())
        )
        session.commit()
        if claimed.rowcount == 0:
            logger.info("Job %s skipped: not in queued state", job_id)
            return

        job = session.get(GenerationJob, job_id)
        if not job:
            logger.error("Job %s not found!", job_id)
            return

        source = session.get(Source, job.source_id)
        source_url = source.url
        needs_fetch = source.fetch_status != FetchStatus.fetched.value
        update_job_progress(job_id, "fetching" if needs_fetch else "parsing")

        # ---- 抓取 ----
        if needs_fetch:
            override = job.source_text_override or None
            result = get_fetcher(source_url).fetch(source_url, source_text_override=override)
            if _is_cancelled(job_id):
                return
            if result.fetch_status == FetchStatus.manual_required.value:
                _fail_job(session, job_id, "需要手动粘贴正文后重新生成")
                return
            if result.fetch_status == FetchStatus.failed.value:
                _fail_job(session, job_id, result.error_message or "文章抓取失败")
                return
            source.fetch_status = result.fetch_status
            source.raw_html = result.raw_html
            source.raw_text = result.raw_text
            source.metadata_json = result.metadata
            source.error_message = result.error_message
            source.updated_at = utcnow()
            session.add(source)
            session.commit()
            update_job_progress(job_id, "parsing")

        # ---- 解析 ----
        parsed = parse_source(source)
        session.add(parsed_to_model(parsed, source.id))
        session.commit()

        # ---- 配图 ----
        update_job_progress(job_id, "images", "下载图片中")
        job_images: list[dict] = []
        if parsed.images:
            job_images = download_images(parsed.images, Path(settings.IMAGE_DIR) / f"job_{job_id}")
            logger.info("Job %s images: found %d urls, downloaded %d",
                        job_id, len(parsed.images), len(job_images))
        if job_images:
            job.images_json = [{"url": im["url"], "file_path": im["file_path"], "web_path": im["web_path"]}
                               for im in job_images]

        # ---- 理解 + 风格上下文 ----
        update_job_progress(job_id, "understanding")
        recorder = StageRecorder()
        stages = GenerationStages(get_llm_provider(), recorder)

        from inkflow.services.style.rules import build_style_context

        understood = stages.understand(parsed, job.user_requirements or "", source_type=source.source_type)
        job.understand_json = understood
        category = understood["category"]

        style_context = build_style_context(
            f"{parsed.title} {understood['summary']} {job.user_requirements or ''}",
            category=category,
        )

        # ---- 生成正文 ----
        if (job.generation_mode or "creative") == "faithful":
            update_job_progress(job_id, "writing", "分段忠实翻译中")
            sections = stages.faithful(
                parsed,
                is_cancelled=lambda: _is_cancelled(job_id),
                on_progress=lambda detail: update_job_progress(job_id, "writing", detail),
            )
        else:
            update_job_progress(job_id, "outlining")
            outline = stages.outline(
                parsed.title, understood["summary"], understood["key_points"], style_context,
                job.user_requirements or "", category=category, source_content=parsed.plain_text,
                source_url=source_url, source_type=source.source_type,
            )
            update_job_progress(job_id, "writing", "整篇生成中")
            content = stages.article(
                parsed.title, understood["summary"], understood["key_points"], understood["angle"],
                outline, style_context, job.user_requirements or "", category=category,
                source_content=parsed.plain_text, key_data=understood["key_data"],
                source_url=source_url, source_type=source.source_type,
            )
            # 去 AI 味：对照清单审查改写（可在设置页关闭；忠实译模式不做，保持忠实性）
            if get_runtime_config_typed("generate")["DEAI_PASS"]:
                update_job_progress(job_id, "polishing", "对照 AI 味清单审查改写中")
                content = stages.deai(content)
            sections = [{"id": "article-1", "title": "", "content": content}]

        # ---- 标题 ----
        update_job_progress(job_id, "titling")
        titles = stages.titles(understood["summary"], understood["angle"], style_context,
                               job.user_requirements or "", category=category,
                               key_data=understood["key_data"])

        if _is_cancelled(job_id):
            return

        for t in titles:
            session.add(TitleCandidate(job_id=job_id, text=t["text"], style=t.get("style"),
                                       score=t.get("score", 7.0)))

        # ---- 组装 ----
        job.prompts_used_json = {"category": category or "", **recorder.snapshot()}
        job.sections_json = sections
        if (job.generation_mode or "creative") == "faithful":
            article_md = assemble_sections(sections, with_heading=False, images=job_images or None)
        else:
            article_md = insert_images_after_intro(sections[0]["content"], job_images or [])
            article_md = normalize_article(article_md)
        article_md = ensure_source_link(article_md, source_url)

        job.article_markdown = article_md
        job.article_html = markdown_to_wechat_html(article_md)
        job.summary = understood["summary"]
        job.status = JobStatus.done.value
        job.updated_at = utcnow()

        session.add(GenerationVersion(job_id=job_id, version_type=VersionType.generated.value,
                                      title=parsed.title, content=article_md))
        session.add(job)
        session.commit()
        update_job_progress(job_id, "done", "生成完成")

        # ---- 导出（失败不影响任务状态） ----
        try:
            export_article(job_id, title=parsed.title)
        except Exception as e:
            logger.warning("Auto export failed for job %s: %s", job_id, e)

    except PipelineCancelled:
        logger.info("Job %s cancelled mid-processing", job_id)
    except Exception as e:
        logger.exception("Job processing failed for job_id=%s", job_id)
        _fail_job(session, job_id, str(e))
    finally:
        session.close()
