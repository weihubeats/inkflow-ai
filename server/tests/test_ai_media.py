"""AI 媒体库：上传 / 地址抓取 / 改提示词 / 筛选搜索 / 删除。"""
from pathlib import Path

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"0" * 100


def _upload(test_client, name, content, ctype="application/octet-stream", prompt="", model=""):
    r = test_client.post(
        "/api/v1/ai-media/upload",
        files={"file": (name, content, ctype)},
        data={"prompt": prompt, "model": model},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_upload_image_and_video(test_client):
    img = _upload(test_client, "gen.png", PNG, "image/png",
                  prompt="a cat astronaut, cinematic lighting", model="flux")
    assert img["kind"] == "image"
    assert img["prompt"] == "a cat astronaut, cinematic lighting"
    assert img["model"] == "flux"
    assert img["web_path"].startswith("/images/ai_media/")
    assert Path(img["file_path"]).exists()

    vid = _upload(test_client, "clip.mp4", MP4, "video/mp4", prompt="ocean waves loop")
    assert vid["kind"] == "video"

    bad = test_client.post("/api/v1/ai-media/upload", files={"file": ("x.txt", b"hi", "text/plain")})
    assert bad.status_code == 400

    # 文件与提示词必填
    no_prompt = test_client.post(
        "/api/v1/ai-media/upload",
        files={"file": ("np.png", PNG, "image/png")},
        data={"prompt": "  "},
    )
    assert no_prompt.status_code == 400
    assert "提示词" in no_prompt.json()["detail"]

    for a in (img, vid):
        assert test_client.delete(f"/api/v1/ai-media/{a['id']}").status_code == 200
        assert not Path(a["file_path"]).exists()
    assert test_client.delete("/api/v1/ai-media/999999").status_code == 404


def test_from_url_kind_by_content_type(test_client, monkeypatch):
    import inkflow.services.ai_media as lib

    def fake_client(*a, **k):
        class Ctx:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url, **kw):
                class R:
                    headers = {"content-type": "video/mp4"}
                    content = MP4

                    def raise_for_status(self):
                        pass

                return R()

        return Ctx()

    monkeypatch.setattr(lib.httpx, "Client", fake_client)
    r = test_client.post("/api/v1/ai-media/from-url", json={
        "url": "https://cdn.example.com/v/abc", "prompt": "demo clip",
    })
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "video"
    assert r.json()["prompt"] == "demo clip"
    test_client.delete(f"/api/v1/ai-media/{r.json()['id']}")


def test_update_filter_search_pagination(test_client):
    a = _upload(test_client, "a1.png", PNG, prompt="cat astronaut")
    b = _upload(test_client, "b1.mp4", MP4, prompt="ocean waves")
    try:
        # 改提示词
        r = test_client.put(f"/api/v1/ai-media/{a['id']}", json={"prompt": "cat astronaut v2", "model": "flux"})
        assert r.status_code == 200
        assert r.json()["prompt"] == "cat astronaut v2"
        assert test_client.put("/api/v1/ai-media/999999", json={"prompt": "x"}).status_code == 404

        # 按类型筛
        only_img = test_client.get("/api/v1/ai-media?kind=image&limit=500").json()
        assert a["id"] in {i["id"] for i in only_img["items"]}
        assert b["id"] not in {i["id"] for i in only_img["items"]}

        # 搜提示词
        q = test_client.get("/api/v1/ai-media?q=astronaut&limit=500").json()
        assert {i["id"] for i in q["items"]} == {a["id"]}

        # 分页不重不漏
        p1 = test_client.get("/api/v1/ai-media?limit=1&offset=0").json()
        p2 = test_client.get("/api/v1/ai-media?limit=1&offset=1").json()
        assert p1["total"] >= 2
        assert p1["items"][0]["id"] != p2["items"][0]["id"]
    finally:
        for asset in (a, b):
            test_client.delete(f"/api/v1/ai-media/{asset['id']}")


def test_migration_0006_creates_table():
    import os
    import sqlite3
    import tempfile

    tmp = Path(tempfile.mkdtemp()) / "old.db"
    con = sqlite3.connect(tmp)
    con.execute("CREATE TABLE sources (id INTEGER PRIMARY KEY, url VARCHAR, url_hash VARCHAR)")
    con.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
    con.execute("INSERT INTO alembic_version VALUES ('0005_image_tags')")
    con.commit()
    con.close()

    from inkflow.core.config import settings

    old_url = settings.DATABASE_URL
    settings.DATABASE_URL = f"sqlite:///{tmp}"
    from inkflow import db as db_mod

    db_mod.reset_engine()
    try:
        from inkflow.db import init_db, table_columns

        init_db()
        assert "prompt" in table_columns("ai_media")
    finally:
        settings.DATABASE_URL = old_url
        db_mod.reset_engine()


def test_video_links_source_image(test_client):
    img = _upload(test_client, "src.png", PNG, "image/png", prompt="mountain castle")
    try:
        # 视频关联源图片
        r = test_client.post(
            "/api/v1/ai-media/upload",
            files={"file": ("clip.mp4", MP4, "video/mp4")},
            data={"prompt": "castle flythrough", "source_id": str(img["id"])},
        )
        assert r.status_code == 200, r.text
        vid = r.json()
        assert vid["source_id"] == img["id"]
        assert vid["source"]["filename"] == img["filename"]

        # 图片卡能看到派生计数，按 source_id 可筛出该视频
        got = test_client.get("/api/v1/ai-media?kind=image&limit=500").json()
        img_row = next(i for i in got["items"] if i["id"] == img["id"])
        assert img_row["derived_count"] >= 1
        children = test_client.get(f"/api/v1/ai-media?source_id={img['id']}").json()
        assert {i["id"] for i in children["items"]} >= {vid["id"]}

        # 源必须是图片：视频不能当源，不存在的 id 也不行；图片也不能关联源
        bad_src = test_client.post(
            "/api/v1/ai-media/upload",
            files={"file": ("c2.mp4", MP4, "video/mp4")},
            data={"prompt": "x", "source_id": str(vid["id"])},
        )
        assert bad_src.status_code == 400
        img_src = test_client.post(
            "/api/v1/ai-media/upload",
            files={"file": ("c4.png", PNG, "image/png")},
            data={"prompt": "x", "source_id": str(img["id"])},
        )
        assert img_src.status_code == 400
        missing = test_client.post(
            "/api/v1/ai-media/upload",
            files={"file": ("c3.mp4", MP4, "video/mp4")},
            data={"prompt": "x", "source_id": "999999"},
        )
        assert missing.status_code == 400

        # 编辑可换源 / 解绑
        upd = test_client.put(f"/api/v1/ai-media/{vid['id']}",
                              json={"source_id": None}).json()
        assert upd["source_id"] is None and upd["source"] is None
        test_client.put(f"/api/v1/ai-media/{vid['id']}", json={"source_id": img["id"]})

        # 删除源图片：视频保留但解除关联
        assert test_client.delete(f"/api/v1/ai-media/{img['id']}").status_code == 200
        orphan = test_client.get(f"/api/v1/ai-media?source_id={img['id']}").json()
        assert orphan["total"] == 0
        assert test_client.delete(f"/api/v1/ai-media/{vid['id']}").status_code == 200
    finally:
        for aid in (img["id"],):
            test_client.delete(f"/api/v1/ai-media/{aid}")
