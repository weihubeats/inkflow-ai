"""GitHub 热点搜集：抓取解析、收集入库、一键转任务。"""
import pytest
from sqlmodel import select

from app.models import GenerationJob, TrendingRepo
from app.services import trending as ts


_TRENDING_HTML = """
<html><body>
<article class="Box-row">
  <h2><a href="/owner-one/repo-one">owner-one/repo-one</a></h2>
  <p class="col-9">A fast log collector written in Rust.</p>
  <span itemprop="programmingLanguage">Rust</span>
  <a href="/owner-one/repo-one/stargazers"><span>1,234</span></a>
  <a href="/owner-one/repo-one/forks"><span>88</span></a>
  210 stars today
</article>
<article class="Box-row">
  <h2><a href="/owner-two/repo-two">owner-two/repo-two</a></h2>
  <p class="col-9">Another trending project.</p>
  <span itemprop="programmingLanguage">Go</span>
  <a href="/owner-two/repo-two/stargazers"><span>2k</span></a>
  <a href="/owner-two/repo-two/forks"><span>120</span></a>
  150 stars today
</article>
</body></html>
"""


@pytest.fixture(autouse=True)
def _reset_state():
    ts._state.update(active=False, date="", stage="", method="", error=None, updated_at=None)
    yield
    ts._state.update(active=False, date="", stage="", method="", error=None, updated_at=None)


def test_parse_trending_html():
    repos = ts._parse_trending_html(_TRENDING_HTML)
    assert len(repos) == 2
    first = repos[0]
    assert first["owner"] == "owner-one"
    assert first["repo"] == "repo-one"
    assert first["language"] == "Rust"
    assert first["stars"] == 1234
    assert first["forks"] == 88
    assert first["stars_today"] == 210
    assert first["url"] == "https://github.com/owner-one/repo-one"


def test_parse_trending_markdown_dedupes():
    md = "[a/b](https://github.com/a/b)\nSome description.\n\n[a/b](https://github.com/a/b)\nAgain.\n"
    repos = ts._parse_trending_markdown(md)
    assert len(repos) == 1
    assert repos[0]["owner"] == "a"
    assert repos[0]["description"] == "Some description."


def test_collect_trending_runs_full_flow(session, monkeypatch):
    monkeypatch.setattr(ts, "fetch_trending", lambda: [
        {"owner": "owner-one", "repo": "repo-one", "url": "https://github.com/owner-one/repo-one",
         "description": "A fast log collector.", "language": "Rust",
         "stars": 1234, "stars_today": 210, "forks": 88},
    ])
    ts.collect_trending()
    # 后台线程，等它跑完
    import time

    for _ in range(50):
        if not ts._state["active"]:
            break
        time.sleep(0.1)
    assert ts._state["stage"] == "done"
    assert ts._state["error"] is None

    rows = session.exec(select(TrendingRepo)).all()
    assert len(rows) == 1
    assert rows[0].ai_summary == "模拟说明：owner-one/repo-one 是今天的热门开源项目，值得关注。"


def test_collect_does_not_duplicate(session, monkeypatch):
    monkeypatch.setattr(ts, "fetch_trending", lambda: [
        {"owner": "owner-one", "repo": "repo-one", "url": "https://github.com/owner-one/repo-one",
         "description": "d", "language": None, "stars": None, "stars_today": None, "forks": None},
    ])
    ts.collect_trending()
    import time

    for _ in range(50):
        if not ts._state["active"]:
            break
        time.sleep(0.1)
    ts.collect_trending()
    for _ in range(50):
        if not ts._state["active"]:
            break
        time.sleep(0.1)

    rows = session.exec(select(TrendingRepo)).all()
    assert len(rows) == 1


def test_repo_to_job_creates_generation_job(session, monkeypatch):
    monkeypatch.setattr("app.services.jobs.enqueue", lambda *a, **k: None)
    session.add(TrendingRepo(
        date="2026-09-05", rank=1, owner="tj", repo="unique-repo",
        url="https://github.com/tj/unique-repo",
        github_description="A fast log collector.", ai_summary="用 Rust 写的日志采集器",
    ))
    session.commit()
    repo = session.exec(select(TrendingRepo).where(TrendingRepo.url == "https://github.com/tj/unique-repo")).first()

    job_id = ts.repo_to_job(repo.id)

    job = session.get(GenerationJob, job_id)
    assert job is not None
    assert job.generation_mode == "creative"
    assert "tj/unique-repo" in (job.user_requirements or "")
    assert "用 Rust 写的日志采集器" in (job.user_requirements or "")


def test_repo_to_job_not_found(session):
    with pytest.raises(ValueError):
        ts.repo_to_job(999999)


def test_trending_api(test_client, session, monkeypatch):
    monkeypatch.setattr(ts, "fetch_trending", lambda: [])
    resp = test_client.get("/api/v1/trending")
    assert resp.status_code == 200
    data = resp.json()
    assert "state" in data and "repos" in data

    collected = test_client.post("/api/v1/trending/collect")
    assert collected.status_code == 200
    assert collected.json()["ok"] is True
