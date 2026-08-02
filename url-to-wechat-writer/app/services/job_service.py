import logging

from sqlmodel import select

from app.database import get_session
from app.models import (
    Feedback,
    FetchStatus,
    GenerationJob,
    GenerationVersion,
    JobStatus,
    ParsedContent,
    Source,
    TitleCandidate,
)
from app.services.generator import GeneratorService
from app.services.queue import enqueue
from app.services.url_service import detect_source_type, is_safe_url, normalize_url, url_hash

logger = logging.getLogger(__name__)


def create_job(url: str, user_requirements: str | None = None, source_text_override: str | None = None, generation_mode: str = "creative") -> int:
    normalized = normalize_url(url)
    if not is_safe_url(normalized):
        raise ValueError(f"Unsafe URL: {url}")

    session = get_session()
    try:
        source_type = detect_source_type(normalized)
        hash_val = url_hash(normalized)

        # Check for existing source
        existing = session.exec(
            select(Source).where(Source.url_hash == hash_val)
        ).first()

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

        # If it's Twitter without override, we still create source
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
    """Delete a job and all its related rows (titles, versions, feedback).
    Also deletes the source and its parsed content when no other job
    references that source."""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")
        source_id = job.source_id

        from app.services.export_service import remove_exported_article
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


def process_job(job_id: int) -> None:
    """Async task to process a generation job."""
    logger.info("Processing job %d", job_id)
    GeneratorService().process_job(job_id)
    logger.info("Job %d processing complete", job_id)


def retry_job(job_id: int, source_text_override: str | None = None) -> int:
    session = get_session()
    job = session.get(GenerationJob, job_id)
    if not job:
        raise ValueError(f"Job {job_id} not found")

    job.status = JobStatus.queued.value
    job.error_message = None
    job.progress_json = {}
    if source_text_override:
        job.source_text_override = source_text_override
        session.get(Source, job.source_id).fetch_status = FetchStatus.pending.value

    session.add(job)
    session.commit()
    session.close()

    # Dispatch to the background worker instead of blocking the request thread
    enqueue(job_id)
    return job_id


def regenerate_job(job_id: int) -> int:
    """Clear all generation outputs for a job and re-run the whole pipeline
    (understand -> outline -> sections -> titles) from the same source."""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")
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

        # Old candidate titles are replaced by the new run
        for tc in session.exec(select(TitleCandidate).where(TitleCandidate.job_id == job_id)).all():
            session.delete(tc)

        session.commit()
    finally:
        session.close()
    logger.info("Job %d regenerating from source", job_id)
    enqueue(job_id)
    return job_id
