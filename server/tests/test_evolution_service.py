import pytest
from sqlmodel import Session, select

from inkflow.models import Source, GenerationJob, SourceType, FetchStatus, JobStatus, Feedback
from inkflow.services.style.evolution import run_evolution
from inkflow.models import EvolutionRun, StyleRule
from tests.conftest import _unique_hash


def _make_feedback(session: Session, rating, comment):
    hash_val = _unique_hash("ev", f"{rating}")
    source = Source(
        url=f"https://example.com/{rating}",
        url_hash=hash_val,
        source_type=SourceType.blog.value,
        fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()

    job = GenerationJob(
        source_id=source.id, status=JobStatus.done.value,
        article_markdown=f"Content for rating {rating}.",
        rating=rating,
        feedback_comment=comment,
    )
    session.add(job)
    session.commit()

    fb = Feedback(
        job_id=job.id,
        rating=rating,
        comment=comment,
        final_content=f"Final content for rating {rating}.",
        diff_json={"similarity_ratio": 0.9},
        metrics_json={"rating": rating},
    )
    session.add(fb)
    session.commit()
    return job


def test_evolution_creates_run(session):
    _make_feedback(session, 9, "很好")
    _make_feedback(session, 8, "不错")
    _make_feedback(session, 3, "太长了")
    _make_feedback(session, 2, "不够深入")

    result = run_evolution(feedback_limit=10)
    run = session.get(EvolutionRun, result["id"])
    assert run is not None
    assert run.feedback_count >= 4


def test_evolution_creates_rules(session):
    _make_feedback(session, 9, "需要代码示例")
    _make_feedback(session, 2, "太水了")

    run_evolution(feedback_limit=10)

    rules = session.exec(select(StyleRule)).all()
    assert len(rules) > 0


def test_evolution_no_feedback(session):
    result = run_evolution(feedback_limit=10)
    run = session.get(EvolutionRun, result["id"])
    assert run is not None
    assert result["feedback_count"] >= 0
    assert result["rules_added"] is not None
