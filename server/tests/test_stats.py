from inkflow.models import GenerationJob, JobStatus, Source, SourceType, StyleRule, TrendingItem
from inkflow.services import stats as stats_service
from tests.conftest import _unique_hash


def _make_job(session, url: str, status: str) -> GenerationJob:
    source = Source(
        url=url, url_hash=_unique_hash("stats", url),
        source_type=SourceType.blog.value,
    )
    session.add(source)
    session.commit()
    job = GenerationJob(source_id=source.id, status=status)
    session.add(job)
    session.commit()
    return job


def test_overview_counts(session, test_client):
    before = stats_service.overview()
    _make_job(session, "https://example.com/stats-1", JobStatus.done.value)
    _make_job(session, "https://example.com/stats-2", JobStatus.queued.value)
    session.add(StyleRule(rule="口语化", enabled=True))
    session.add(StyleRule(rule="禁用规则", enabled=False))
    session.add(TrendingItem(date="2099-01-01", source_key="github", rank=1,
                             title="t", url="https://example.com/stats-t"))
    session.commit()

    data = stats_service.overview()
    assert data["jobs"]["total"] == before["jobs"]["total"] + 2
    assert data["jobs"]["by_status"]["done"] == before["jobs"]["by_status"]["done"] + 1
    assert data["jobs"]["by_status"]["queued"] == before["jobs"]["by_status"]["queued"] + 1
    assert data["jobs"]["recent"][0]["url"] == "https://example.com/stats-2"
    assert data["jobs"]["recent"][1]["url"] == "https://example.com/stats-1"
    assert data["style"]["rules_total"] == before["style"]["rules_total"] + 2
    assert data["style"]["rules_enabled"] == before["style"]["rules_enabled"] + 1

    resp = test_client.get("/api/v1/stats/overview")
    assert resp.status_code == 200
    assert resp.json()["jobs"]["total"] == data["jobs"]["total"]
