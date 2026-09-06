from pathlib import Path

from inkflow.core.config import settings
from inkflow.models import (
    FetchStatus,
    GenerationJob,
    JobStatus,
    ParsedContent,
    Source,
    SourceType,
    TitleCandidate,
)
from inkflow.services.pipeline.export import (
    _safe_filename,
    export_article,
    remove_exported_article,
)
from inkflow.services.jobs import save_final_content
from tests.conftest import _unique_hash


def _make_done_job(session, artifact_dir: Path | None = None):
    image_dir = artifact_dir or (settings.IMAGE_DIR / "job_99")
    image_dir.mkdir(parents=True, exist_ok=True)
    img_path = image_dir / "img_001.png"
    img_path.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    source = Source(
        url="https://example.com/export-test",
        url_hash=_unique_hash("export", "src"),
        source_type=SourceType.blog.value,
        fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.flush()

    session.add(
        ParsedContent(
            source_id=source.id,
            title="导出测试文章",
            plain_text="正文内容",
            markdown_text="正文",
            images_json=[{"url": "https://example.com/1.png", "file_path": str(img_path)}],
        )
    )
    session.flush()

    job = GenerationJob(
        source_id=source.id,
        status=JobStatus.done.value,
        article_html="<p>html</p>",
    )
    job.article_markdown = (
        "# 导出测试文章\n\n开头配图：\n\n![配图](/images/job_99/img_001.png)\n\n正文段落。"
    )
    job.images_json = [
        {"url": "https://example.com/1.png", "file_path": str(img_path), "web_path": "/images/job_99/img_001.png"}
    ]
    session.add(job)
    session.commit()
    return job


def test_safe_filename_keeps_chinese_and_strips_forbidden():
    assert _safe_filename("生产环境实战：8000万/表*结构?a") == "生产环境实战：8000万 表 结构 a"
    assert _safe_filename("   ") == "untitled-article"


def test_export_article_writes_markdown_and_copies_images(session, tmp_path):
    job = _make_done_job(session)
    out = export_article(job.id, output_dir=tmp_path)

    assert out is not None
    dest = Path(out)
    assert dest.name == "导出测试文章.md"
    assert dest.exists()
    content = dest.read_text(encoding="utf-8")
    # 图片引用改写成本地相对路径
    assert "](/images/job_99/img_001.png)" not in content
    assert "](./images/job_99/img_001.png)" in content

    copied = tmp_path / "images" / "job_99" / "img_001.png"
    assert copied.exists()
    assert copied.read_bytes() == (settings.IMAGE_DIR / "job_99" / "img_001.png").read_bytes()

    session.refresh(job)
    assert job.exported_file_path == str(dest)


def test_export_article_no_content_returns_none(session, tmp_path):
    job = _make_done_job(session)
    job.final_content = None
    job.article_markdown = "   "
    session.add(job)
    session.commit()

    assert export_article(job.id, output_dir=tmp_path) is None


def test_export_overwrites_new_title_and_removes_old(session, tmp_path):
    job = _make_done_job(session)
    first = export_article(job.id, output_dir=tmp_path)
    assert Path(first).exists()

    # 用户选定标题后重新导出到新文件名，旧文件应被清理
    job.final_content = "# 新标题\n\n![配图](/images/job_99/img_001.png)\n\n正文。"
    from inkflow.models import TitleCandidate

    tc = TitleCandidate(job_id=job.id, text="新标题")
    session.add(tc)
    session.commit()
    session.refresh(job)
    job.selected_title_id = tc.id
    session.add(job)
    session.commit()

    second = export_article(job.id, output_dir=tmp_path)
    assert Path(second).name == "新标题.md"
    assert Path(first).exists() is False
    assert "](./images/job_99/img_001.png)" in Path(second).read_text(encoding="utf-8")


def test_save_final_keeps_selected_title_and_exports_with_it(session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ARTICLE_OUTPUT_DIR", tmp_path)
    job = _make_done_job(session)
    session.refresh(job)
    tc = TitleCandidate(job_id=job.id, text="用户选的标题")
    session.add(tc)
    session.commit()
    session.refresh(job)
    job.selected_title_id = tc.id
    session.add(job)
    session.commit()

    # 保存最终稿时未传 selected_title_id，不应把已选标题清掉
    save_final_content(job.id, "# 正文内容", None)

    session.refresh(job)
    assert job.selected_title_id == tc.id
    out = export_article(job.id, output_dir=tmp_path)
    assert Path(out).name == "用户选的标题.md"


def test_save_final_with_selected_title_updates_selection(session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ARTICLE_OUTPUT_DIR", tmp_path)
    job = _make_done_job(session)
    session.refresh(job)
    tc = TitleCandidate(job_id=job.id, text="新选标题")
    session.add(tc)
    session.commit()

    save_final_content(job.id, "# 正文内容", tc.id)

    session.refresh(job)
    assert job.selected_title_id == tc.id
    out = export_article(job.id, output_dir=tmp_path)
    assert Path(out).name == "新选标题.md"


def test_remove_exported_article_cleans_md_and_images(session, tmp_path):
    job = _make_done_job(session)
    out = Path(export_article(job.id, output_dir=tmp_path))

    session.refresh(job)
    remove_exported_article(job, output_dir=tmp_path)

    assert out.exists() is False
    assert (tmp_path / "images" / "job_99").exists() is False