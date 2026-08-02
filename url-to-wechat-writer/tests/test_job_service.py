import pytest
from sqlmodel import select

from app.models import (
    Feedback,
    FetchStatus,
    GenerationJob,
    GenerationVersion,
    JobStatus,
    ParsedContent,
    Source,
    SourceType,
    TitleCandidate,
)
from app.services.generator import GeneratorService
from app.services.job_service import delete_job, regenerate_job
from tests.conftest import _unique_hash


def _make_done_job(session) -> GenerationJob:
    hash_val = _unique_hash("reg", "test")
    source = Source(
        url="https://example.com/article",
        url_hash=hash_val,
        source_type=SourceType.blog.value,
        fetch_status=FetchStatus.fetched.value,
        raw_html="<html><head><title>Test Title</title></head><body><p>Hello world content here.</p></body></html>",
        raw_text="Hello world content here. This is a test article about something interesting.",
        metadata_json={"method": "test"},
    )
    session.add(source)
    session.commit()

    job = GenerationJob(
        source_id=source.id,
        status=JobStatus.done.value,
        understand_json={"summary": "旧摘要"},
        sections_json=[{"id": "s1", "title": "旧段落", "content": "旧内容"}],
        article_markdown="# 旧文章",
        article_html="<p>旧文章</p>",
        summary="旧摘要",
        final_content="# 旧文章最终稿",
    )
    session.add(job)
    session.commit()

    session.add(TitleCandidate(job_id=job.id, text="旧标题", style="通用", score=7.0))
    session.add(TitleCandidate(job_id=job.id, text="旧标题2", style="通用", score=6.0))
    session.commit()
    return job


def test_regenerate_job_clears_outputs(session, monkeypatch):
    monkeypatch.setattr("app.services.job_service.enqueue", lambda *a, **k: None)
    job = _make_done_job(session)

    regenerate_job(job.id)
    session.expire_all()

    job = session.get(GenerationJob, job.id)
    assert job.status == JobStatus.queued.value
    assert job.understand_json == {}
    assert job.sections_json == []
    assert job.article_markdown is None
    assert job.article_html is None
    assert job.summary is None
    assert job.final_content is None
    assert job.error_message is None

    titles = session.exec(select(TitleCandidate).where(TitleCandidate.job_id == job.id)).all()
    assert titles == []


def test_regenerate_job_rejects_active_job(session, monkeypatch):
    monkeypatch.setattr("app.services.job_service.enqueue", lambda *a, **k: None)
    job = _make_done_job(session)
    job.status = JobStatus.queued.value
    session.add(job)
    session.commit()

    with pytest.raises(ValueError):
        regenerate_job(job.id)


def test_regenerate_job_runs_full_pipeline(session, monkeypatch):
    monkeypatch.setattr("app.services.job_service.enqueue", lambda *a, **k: None)
    job = _make_done_job(session)
    old_markdown = job.article_markdown

    regenerate_job(job.id)
    GeneratorService().process_job(job.id)

    session.refresh(job)
    assert job.status == JobStatus.done.value
    assert job.article_markdown is not None
    assert job.article_markdown != old_markdown
    assert len(job.sections_json) >= 4
    assert job.progress_json.get("step") == "done"
    titles = session.exec(select(TitleCandidate).where(TitleCandidate.job_id == job.id)).all()
    assert len(titles) >= 10


def _make_job_with_related(session, url: str, hash_prefix: str) -> GenerationJob:
    source = Source(
        url=url,
        url_hash=_unique_hash(hash_prefix, url),
        source_type=SourceType.blog.value,
        fetch_status=FetchStatus.fetched.value,
        raw_text="正文内容",
    )
    session.add(source)
    session.commit()

    job = GenerationJob(source_id=source.id, status=JobStatus.done.value)
    session.add(job)
    session.commit()

    session.add(TitleCandidate(job_id=job.id, text="标题", score=5.0))
    session.add(GenerationVersion(job_id=job.id, content="版本内容"))
    session.add(Feedback(job_id=job.id, rating=4, comment="不错"))
    session.add(ParsedContent(source_id=source.id, title="标题", plain_text="正文内容", markdown_text="正文"))
    session.commit()
    return job


def test_delete_job_removes_related_rows_and_orphaned_source(session):
    job = _make_job_with_related(session, "https://example.com/delete-a", "del")
    source_id = job.source_id

    delete_job(job.id)
    session.expunge_all()

    assert session.get(GenerationJob, job.id) is None
    assert session.get(Source, source_id) is None
    assert session.exec(select(TitleCandidate).where(TitleCandidate.job_id == job.id)).all() == []
    assert session.exec(select(GenerationVersion).where(GenerationVersion.job_id == job.id)).all() == []
    assert session.exec(select(Feedback).where(Feedback.job_id == job.id)).all() == []
    assert session.exec(select(ParsedContent).where(ParsedContent.source_id == source_id)).all() == []


def test_delete_job_keeps_shared_source(session):
    job_a = _make_job_with_related(session, "https://example.com/delete-b", "del")
    source_id = job_a.source_id
    job_b = GenerationJob(source_id=source_id, status=JobStatus.queued.value)
    session.add(job_b)
    session.commit()
    job_b_id = job_b.id

    delete_job(job_a.id)
    session.expunge_all()

    assert session.get(GenerationJob, job_a.id) is None
    assert session.get(Source, source_id) is not None
    assert session.get(GenerationJob, job_b_id) is not None


def test_delete_job_not_found(session):
    with pytest.raises(ValueError):
        delete_job(999999)
