"""文章列表 API：导出目录扫描 / 内容 / 配图 / 删除 / 任务关联。"""
from pathlib import Path

from inkflow.models import GenerationJob
from inkflow.services.jobs import set_job_cover
from inkflow.services.pipeline.export import export_article
from tests.conftest import _unique_hash

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def _make_exported_job(session, title="列表测试文章"):
    from inkflow.models import FetchStatus, JobStatus, Source, SourceType
    from inkflow.services.image_library import save_upload

    asset = save_upload("cover.png", PNG, "image/png")
    source = Source(
        url=f"https://example.com/{_unique_hash('art', title)}",
        url_hash=_unique_hash("arth", title),
        source_type=SourceType.blog.value,
        fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()
    job = GenerationJob(
        source_id=source.id, status=JobStatus.done.value,
        article_markdown=f"# {title}\n\n正文段落。",
    )
    session.add(job)
    session.commit()
    set_job_cover(job.id, asset["web_path"])
    session.expire_all()
    return job, asset


def test_list_get_and_image_serving(test_client, session, tmp_path, monkeypatch):
    from inkflow.core.config import settings

    monkeypatch.setattr(settings, "ARTICLE_OUTPUT_DIR", tmp_path)
    job, asset = _make_exported_job(session)
    out = Path(export_article(job.id, output_dir=tmp_path))
    assert out.exists()

    listing = test_client.get("/api/v1/articles").json()
    assert listing["total"] >= 1
    item = next(i for i in listing["items"] if i["filename"] == out.name)
    assert item["job_id"] == job.id
    assert item["word_count"] > 0
    assert item["cover"] and item["cover"].startswith("/api/v1/articles/images/")

    # 配图 serving：images 路由必须优先于 {filename} 路由
    img = test_client.get(item["cover"])
    assert img.status_code == 200, img.text[:200]
    assert img.content.startswith(b"\x89PNG")

    detail = test_client.get(f"/api/v1/articles/{out.name}").json()
    assert "正文段落" in detail["content"]
    assert detail["job_id"] == job.id

    # 任务列表携带 article_file，可跳文章列表
    jobs = test_client.get("/api/v1/jobs").json()["items"]
    row = next(j for j in jobs if j["id"] == job.id)
    assert row["article_file"] == out.name


def test_article_not_found_and_bad_names(test_client, tmp_path, monkeypatch):
    from inkflow.core.config import settings

    monkeypatch.setattr(settings, "ARTICLE_OUTPUT_DIR", tmp_path)
    assert test_client.get("/api/v1/articles/不存在.md").status_code == 404
    # 目录穿越：HTTP 层会规范化 ..（到不了业务代码），直接断言校验函数拦截
    import pytest

    from inkflow.api.articles import _check_filename

    for bad in ("../app.db", "a/b.md", "", "x.txt"):
        with pytest.raises(ValueError):
            _check_filename(bad)
    assert _check_filename("正常标题.md") == "正常标题.md"
    assert test_client.get("/api/v1/articles/images/不存在.png").status_code == 404
    assert test_client.delete("/api/v1/articles/不存在.md").status_code == 404


def test_delete_article_clears_job_link(test_client, session, tmp_path, monkeypatch):
    from inkflow.core.config import settings

    monkeypatch.setattr(settings, "ARTICLE_OUTPUT_DIR", tmp_path)
    job, _ = _make_exported_job(session, title="待删文章")
    out = Path(export_article(job.id, output_dir=tmp_path))
    assert out.exists()

    r = test_client.delete(f"/api/v1/articles/{out.name}")
    assert r.status_code == 200
    assert not out.exists()

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    assert job.exported_file_path is None

    listing = test_client.get("/api/v1/articles").json()
    assert all(i["filename"] != out.name for i in listing["items"])
