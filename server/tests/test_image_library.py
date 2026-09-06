"""图片库：上传 / 列表 / 删除 / 设为封面 / 导出带封面。"""
from pathlib import Path

from sqlmodel import select

from inkflow.models import GenerationJob
from tests.conftest import _unique_hash

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def test_upload_list_delete_image(test_client):
    r = test_client.post("/api/v1/images/upload", files={"file": ("cover.png", PNG, "image/png")})
    assert r.status_code == 200, r.text
    asset = r.json()
    assert asset["web_path"].startswith("/images/library/")
    assert asset["tags"] == []
    assert Path(asset["file_path"]).exists()

    listing = test_client.get("/api/v1/images").json()
    assert listing["total"] >= 1
    assert any(i["id"] == asset["id"] for i in listing["items"])

    assert test_client.delete(f"/api/v1/images/{asset['id']}").status_code == 200
    assert Path(asset["file_path"]).exists() is False

    missing = test_client.delete("/api/v1/images/999999")
    assert missing.status_code == 404


def test_upload_rejects_non_image(test_client):
    r = test_client.post("/api/v1/images/upload", files={"file": ("x.txt", b"hi", "text/plain")})
    assert r.status_code == 400


def test_set_cover_and_export_prepends_cover(test_client, session, tmp_path, monkeypatch):
    from inkflow.models import FetchStatus, JobStatus, Source, SourceType

    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    r = test_client.post("/api/v1/images/upload", files={"file": ("fm.png", PNG, "image/png")})
    web_path = r.json()["web_path"]
    name = Path(web_path).name

    source = Source(
        url="https://example.com/cover", url_hash=_unique_hash("cover", "src"),
        source_type=SourceType.blog.value, fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()
    job = GenerationJob(source_id=source.id, status=JobStatus.done.value,
                        article_markdown="# 标题\n\n正文")
    session.add(job)
    session.commit()

    # 非图片库路径拒绝
    bad = test_client.put(f"/api/v1/jobs/{job.id}/cover", json={"web_path": "/images/library/nope.png"})
    assert bad.status_code == 400

    ok = test_client.put(f"/api/v1/jobs/{job.id}/cover", json={"web_path": web_path})
    assert ok.status_code == 200
    assert test_client.get(f"/api/v1/jobs/{job.id}").json()["cover_image"] == web_path

    from inkflow.services.pipeline.export import export_article

    out = export_article(job.id, output_dir=tmp_path)
    content = Path(out).read_text(encoding="utf-8")
    assert content.startswith(f"![封面](./images/library/{name})")
    assert (tmp_path / "images" / "library" / name).exists()

    # 清除封面后导出不再带封面
    test_client.put(f"/api/v1/jobs/{job.id}/cover", json={"web_path": None})
    session.expire_all()
    out2 = export_article(job.id, output_dir=tmp_path)
    assert "![封面]" not in Path(out2).read_text(encoding="utf-8")


def _mock_image_client(monkeypatch, content: bytes, content_type: str):
    import inkflow.services.image_library as lib

    def fake_client(*a, **k):
        class R:
            headers = {"content-type": content_type}

            def raise_for_status(self):
                pass

        class Ctx:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url, **kw):
                r = R()
                r.content = content
                return r

        return Ctx()

    monkeypatch.setattr(lib.httpx, "Client", fake_client)


def test_from_url_without_extension_uses_format_param(test_client, monkeypatch):
    """用户用例：pbs.twimg.com/media/xxx?format=jpg&name=large（路径无扩展名）。"""
    _mock_image_client(monkeypatch, b"\xff\xd8\xff" + b"0" * 100, "image/jpeg")
    r = test_client.post("/api/v1/images/from-url", json={
        "url": "https://pbs.twimg.com/media/HRgyeSAaYAAiSLj?format=jpg&name=large",
    })
    assert r.status_code == 200, r.text
    asset = r.json()
    assert asset["web_path"].endswith(".jpg"), asset["web_path"]
    assert Path(asset["file_path"]).exists()


def test_from_url_uses_content_type_when_no_hint(test_client, monkeypatch):
    _mock_image_client(monkeypatch, b"\x89PNG\r\n\x1a\n" + b"0" * 100, "image/png")
    r = test_client.post("/api/v1/images/from-url", json={"url": "https://cdn.example.com/img/abc"})
    assert r.status_code == 200, r.text
    assert r.json()["web_path"].endswith(".png")


def test_from_url_rejects_non_image(test_client, monkeypatch):
    _mock_image_client(monkeypatch, b"<html>nope</html>", "text/html")
    r = test_client.post("/api/v1/images/from-url", json={"url": "https://example.com/page"})
    assert r.status_code == 400


def test_from_url_rejects_unsafe_url(test_client):
    r = test_client.post("/api/v1/images/from-url", json={"url": "http://127.0.0.1/secret.png"})
    assert r.status_code == 400

    r2 = test_client.post("/api/v1/images/from-url", json={"url": ""})
    assert r2.status_code == 400


def _mock_image_client_by_url(monkeypatch, mapping: dict):
    """按 URL 子串返回不同图片/错误，key 为匹配到的 URL 片段。"""
    import inkflow.services.image_library as lib

    def fake_client(*a, **k):
        class Ctx:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url, **kw):
                for frag, (body, ctype) in mapping.items():
                    if frag in url:
                        if isinstance(body, Exception):
                            raise body
                        class R:
                            headers = {"content-type": ctype}
                            content = body

                            def raise_for_status(self):
                                pass

                        return R()
                raise RuntimeError(f"unexpected url {url}")

        return Ctx()

    monkeypatch.setattr(lib.httpx, "Client", fake_client)


def test_from_url_twitter_upgrades_to_orig(test_client, monkeypatch):
    """粘贴 small 地址也要存原图：优先抓 name=orig。"""
    _mock_image_client_by_url(monkeypatch, {
        "name=orig": (b"\xff\xd8\xffORIG" + b"0" * 100, "image/jpeg"),
        "name=small": (b"\xff\xd8\xffSMALL", "image/jpeg"),
    })
    r = test_client.post("/api/v1/images/from-url", json={
        "url": "https://pbs.twimg.com/media/HRgyeSAaYAAiSLj?format=jpg&name=small",
    })
    assert r.status_code == 200, r.text
    asset = r.json()
    assert asset["web_path"].endswith(".jpg")
    assert Path(asset["file_path"]).read_bytes().startswith(b"\xff\xd8\xffORIG")


def test_from_url_twitter_falls_back_when_orig_fails(test_client, monkeypatch):
    """orig 抓不到时回退用户原地址，不直接失败。"""
    _mock_image_client_by_url(monkeypatch, {
        "name=orig": (RuntimeError("boom"), "image/jpeg"),
        "name=large": (b"\xff\xd8\xffLARGE" + b"0" * 100, "image/jpeg"),
    })
    r = test_client.post("/api/v1/images/from-url", json={
        "url": "https://pbs.twimg.com/media/HRgyeSAaYAAiSLj?format=jpg&name=large",
    })
    assert r.status_code == 200, r.text
    assert Path(r.json()["file_path"]).read_bytes().startswith(b"\xff\xd8\xffLARGE")


def _upload(test_client, name, tags=None):
    files = {"file": (name, PNG, "image/png")}
    data = {"tags": tags} if tags is not None else None
    r = test_client.post("/api/v1/images/upload", files=files, data=data)
    assert r.status_code == 200, r.text
    return r.json()


def test_image_tags_crud_and_filter(test_client):
    a = _upload(test_client, "ta.png", tags="封面, 科技,封面")
    assert a["tags"] == ["封面", "科技"]
    b = _upload(test_client, "tb.png", tags="科技")
    c = _upload(test_client, "tc.png")

    # 打标覆盖：去重/截断由后端归一化
    r = test_client.put(f"/api/v1/images/{a['id']}/tags", json={"tags": [" 封面 ", "AI", "AI", "x" * 50]})
    assert r.status_code == 200
    assert r.json()["tags"] == ["封面", "AI", "x" * 20]

    # 单标签筛选
    only_ai = test_client.get("/api/v1/images?tag=AI").json()
    assert {i["id"] for i in only_ai["items"]} == {a["id"]}

    # 多标签 AND：同时有 封面+AI 的只有 a
    both = test_client.get("/api/v1/images?tag=封面&tag=AI").json()
    assert [i["id"] for i in both["items"]] == [a["id"]]

    # 标签云带计数
    cloud = {t["tag"]: t["count"] for t in test_client.get("/api/v1/images/tags").json()["items"]}
    assert cloud.get("封面") == 1 and cloud.get("AI") == 1 and cloud.get("科技") == 1

    assert test_client.put("/api/v1/images/999999/tags", json={"tags": ["x"]}).status_code == 404
    for asset in (a, b, c):
        test_client.delete(f"/api/v1/images/{asset['id']}")


def test_from_url_with_tags(test_client, monkeypatch):
    _mock_image_client(monkeypatch, b"\x89PNG\r\n\x1a\n" + b"0" * 100, "image/png")
    r = test_client.post("/api/v1/images/from-url", json={
        "url": "https://cdn.example.com/img/abc", "tags": ["封面"],
    })
    assert r.status_code == 200, r.text
    assert r.json()["tags"] == ["封面"]
    assert r.json()["used_by"] == []
    test_client.delete(f"/api/v1/images/{r.json()['id']}")


def _make_job_with_cover(session, test_client, web_path, title):
    from inkflow.models import FetchStatus, GenerationJob, JobStatus, Source, SourceType, TitleCandidate

    source = Source(
        url=f"https://example.com/{_unique_hash('use', title)}",
        url_hash=_unique_hash("useh", title),
        source_type=SourceType.blog.value, fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()
    job = GenerationJob(source_id=source.id, status=JobStatus.done.value,
                        article_markdown="# 正文")
    session.add(job)
    session.commit()
    tc = TitleCandidate(job_id=job.id, text=title)
    session.add(tc)
    session.commit()
    session.refresh(tc)
    job.selected_title_id = tc.id
    session.add(job)
    session.commit()
    test_client.put(f"/api/v1/jobs/{job.id}/cover", json={"web_path": web_path})
    return job


def test_cover_usage_marked_and_listed(test_client, session):
    from inkflow.models import GenerationJob

    asset = _upload(test_client, "used.png")
    other = _upload(test_client, "unused.png")
    try:
        job1 = _make_job_with_cover(session, test_client, asset["web_path"], "使用封面的文章甲")
        job2 = _make_job_with_cover(session, test_client, asset["web_path"], "使用封面的文章乙")

        items = {i["web_path"]: i for i in test_client.get("/api/v1/images?limit=500").json()["items"]}
        used = items[asset["web_path"]]["used_by"]
        assert [(u["job_id"], u["title"]) for u in used] == [
            (job1.id, "使用封面的文章甲"), (job2.id, "使用封面的文章乙")]
        assert items[other["web_path"]]["used_by"] == []

        # 取消一个封面后引用消失
        test_client.put(f"/api/v1/jobs/{job2.id}/cover", json={"web_path": None})
        items = {i["web_path"]: i for i in test_client.get("/api/v1/images?limit=500").json()["items"]}
        assert [u["job_id"] for u in items[asset["web_path"]]["used_by"]] == [job1.id]

        # 删除图片自动解绑剩余任务的封面
        assert test_client.delete(f"/api/v1/images/{asset['id']}").status_code == 200
        session.expire_all()
        assert session.get(GenerationJob, job1.id).cover_image is None
    finally:
        test_client.delete(f"/api/v1/images/{other['id']}")
