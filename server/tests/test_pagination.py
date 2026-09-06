"""全站列表分页：limit/offset/total 契约 + 服务端搜索。"""
from pathlib import Path


def test_style_rules_pagination(test_client):
    for i in range(5):
        r = test_client.post("/api/v1/style/rules", json={"rule": f"分页测试规则 {i}"})
        assert r.status_code == 200
    try:
        p1 = test_client.get("/api/v1/style/rules?limit=2&offset=0").json()
        assert p1["total"] >= 5 and len(p1["items"]) == 2
        p2 = test_client.get("/api/v1/style/rules?limit=2&offset=2").json()
        assert len(p2["items"]) == 2
        assert not ({i["id"] for i in p1["items"]} & {i["id"] for i in p2["items"]})
    finally:
        for r in test_client.get("/api/v1/style/rules?limit=500").json()["items"]:
            if r["rule"].startswith("分页测试规则"):
                test_client.delete(f"/api/v1/style/rules/{r['id']}")


def test_style_evolution_pagination(test_client):
    test_client.post("/api/v1/style/evolution")
    test_client.post("/api/v1/style/evolution")
    d = test_client.get("/api/v1/style/evolution?limit=1&offset=0").json()
    assert d["total"] >= 2 and len(d["items"]) == 1
    d2 = test_client.get("/api/v1/style/evolution?limit=1&offset=1").json()
    assert len(d2["items"]) == 1
    assert d["items"][0]["id"] != d2["items"][0]["id"]


def test_articles_pagination_and_search(test_client, tmp_path, monkeypatch):
    from inkflow.core.config import settings

    monkeypatch.setattr(settings, "ARTICLE_OUTPUT_DIR", tmp_path)
    for name in ("分页甲", "分页乙", "其它文章"):
        (tmp_path / f"{name}.md").write_text(f"# {name}\n\n正文", encoding="utf-8")

    p1 = test_client.get("/api/v1/articles?limit=2&offset=0").json()
    assert p1["total"] == 3 and len(p1["items"]) == 2
    p2 = test_client.get("/api/v1/articles?limit=2&offset=2").json()
    assert len(p2["items"]) == 1

    q = test_client.get("/api/v1/articles?q=分页").json()
    assert q["total"] == 2
    assert all("分页" in i["title"] for i in q["items"])


def test_trending_items_pagination(test_client, session):
    from inkflow.models import TrendingItem

    for i in range(5):
        session.add(TrendingItem(date="2099-01-01", source_key="pagetest", rank=i + 1,
                                 title=f"分页热点 {i}", url=f"https://example.com/{i}"))
    session.commit()

    d = test_client.get("/api/v1/trending/items?source=pagetest&date=2099-01-01&limit=2&offset=0").json()
    assert d["total"] == 5 and len(d["items"]) == 2
    assert [i["rank"] for i in d["items"]] == [1, 2]
    d2 = test_client.get("/api/v1/trending/items?source=pagetest&date=2099-01-01&limit=2&offset=2").json()
    assert [i["rank"] for i in d2["items"]] == [3, 4]


def test_jobs_and_images_pagination(test_client, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    for i in range(3):
        test_client.post("/api/v1/jobs", json={"url": f"https://example.com/page-{i}"})
    d = test_client.get("/api/v1/jobs?limit=2&offset=0").json()
    assert d["total"] >= 3 and len(d["items"]) == 2
    d2 = test_client.get("/api/v1/jobs?limit=2&offset=2").json()
    assert len(d2["items"]) >= 1
    assert d["items"][0]["id"] != d2["items"][0]["id"]
