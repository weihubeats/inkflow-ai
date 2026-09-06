import pytest
from sqlmodel import Session, select

from inkflow.models import Source, GenerationJob, SourceType, FetchStatus, JobStatus
from inkflow.services.style.feedback import save_feedback
from inkflow.models import Feedback, GenerationVersion, VersionType
from tests.conftest import _unique_hash


def _make_job(session: Session):
    hash_val = _unique_hash("fb", "test1")
    source = Source(
        url="https://example.com", url_hash=hash_val,
        source_type=SourceType.blog.value, fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()

    job = GenerationJob(
        source_id=source.id, status=JobStatus.done.value,
        article_markdown="## Original\n\nSome content here.",
    )
    session.add(job)
    session.commit()
    return job.id


def test_save_feedback(session):
    job_id = _make_job(session)
    # Refresh to get the actual job id
    job = session.get(GenerationJob, job_id)
    session.refresh(job)
    job_id = job.id

    save_feedback(
        job_id=job_id,
        rating=8,
        comment="很好",
        final_content="## Original\n\nSome revised content.",
        selected_title_id=None,
    )

    fb = session.exec(select(Feedback).where(Feedback.job_id == job_id)).first()
    assert fb.rating == 8
    assert fb.comment == "很好"
    assert "similarity_ratio" in fb.diff_json
    assert fb.diff_json["similarity_ratio"] > 0


def test_save_feedback_no_content(session):
    job_id = _make_job(session)
    job = session.get(GenerationJob, job_id)
    session.refresh(job)
    job_id = job.id

    save_feedback(
        job_id=job_id,
        rating=5,
        comment="一般",
        final_content="",
        selected_title_id=None,
    )

    fb = session.exec(select(Feedback).where(Feedback.job_id == job_id)).first()
    assert fb.rating == 5


def test_save_feedback_creates_version(session):
    job_id = _make_job(session)
    job = session.get(GenerationJob, job_id)
    session.refresh(job)
    job_id = job.id

    save_feedback(
        job_id=job_id,
        rating=9,
        comment="优秀",
        final_content="Final version.",
        selected_title_id=None,
    )

    versions = session.exec(
        select(GenerationVersion).where(GenerationVersion.job_id == job_id)
    ).all()
    final_versions = [v for v in versions if v.version_type == VersionType.final.value]
    assert len(final_versions) >= 1
