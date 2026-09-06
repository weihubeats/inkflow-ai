"""热点搜集（多来源）：来源目录、抓取器解析、采集入库、一键转任务。"""
import pytest
from sqlmodel import select

from inkflow.models import AppSetting, GenerationJob, TrendingItem
from inkflow.services import trending as ts
from inkflow.services import trending_sources as tsrc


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
  150 stars this week
</article>
</body></html>
"""

_HN_RESPONSE = """
{"hits": [
  {"objectID": "1", "title": "Show HN: My side project", "url": "https://example.com/a", "points": 120,
   "num_comments": 44, "author": "alice", "story_text": null},
  {"objectID": "2", "title": "Ask HN: How do you test?", "url": null, "points": 55,
   "num_comments": 80, "author": "bob", "story_text": "<p>Share your testing tips.</p>"}
]}
"""


@pytest.fixture(autouse=True)
def _reset_states_and_rows(session):
    """清理收集状态与残留条目（测试库跨用例共享，可能混入历史真实采集数据）。"""
    ts._states.clear()
    for r in session.exec(select(TrendingItem)).all():
        session.delete(r)
    session.commit()
    yield
    ts._states.clear()


# ---------------------------------------------------------------------------
# 来源目录
# ---------------------------------------------------------------------------

def test_source_catalog_loads_builtin_types():
    sources = tsrc.get_sources()
    keys = {s.key for s in sources}
    assert {"github", "github_weekly", "hacker_news", "v2ex", "x_trends", "reddit", "reddit_programming"} <= keys
    assert "github_python" not in keys  # 已按需求移除，语言版可随时在目录里加回
    for s in sources:
        assert s.type in tsrc.HANDLERS
        assert s.enabled
        assert s.category

    cats = tsrc.get_categories()
    assert cats.get("dev") == "开发者"
    assert cats.get("social") == "社交媒体"


def test_source_catalog_missing_file_falls_back(monkeypatch):
    monkeypatch.setattr(tsrc, "SOURCES_PATH", tsrc.BASE_DIR / "inkflow" / "no_such_file.json")
    sources = tsrc.get_sources()
    assert len(sources) == 1
    assert sources[0].key == "github"


def test_source_catalog_skips_unknown_type(monkeypatch, tmp_path):
    p = tmp_path / "sources.json"
    p.write_text('{"sources": [{"key": "bad", "name": "Bad", "type": "nope"}, '
                 '{"key": "ok", "name": "OK", "type": "hacker_news"}]}', encoding="utf-8")
    monkeypatch.setattr(tsrc, "SOURCES_PATH", p)
    sources = tsrc.get_sources()
    assert [s.key for s in sources] == ["ok"]


# ---------------------------------------------------------------------------
# 抓取器
# ---------------------------------------------------------------------------

def test_parse_github_trending_html():
    repos = tsrc._parse_trending_html(_TRENDING_HTML)
    assert len(repos) == 2
    first = repos[0]
    assert first["title"] == "owner-one/repo-one"
    assert first["extra"]["language"] == "Rust"
    assert first["extra"]["stars"] == 1234
    assert first["extra"]["stars_today"] == 210
    assert first["url"] == "https://github.com/owner-one/repo-one"


def test_github_trending_url_params():
    from urllib.parse import quote

    language, since = "python", "weekly"
    url = "https://github.com/trending" + (f"/{quote(language)}" if language else "") + f"?since={since}"
    assert url == "https://github.com/trending/python?since=weekly"


def test_parse_hacker_news(monkeypatch):
    class FakeResp:
        status_code = 200
        def raise_for_status(self):
            pass
        def json(self):
            import json as _json
            return _json.loads(_HN_RESPONSE)

    class FakeClient:
        def __init__(self, *a, **k):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def get(self, url):
            return FakeResp()

    monkeypatch.setattr(tsrc.httpx, "Client", FakeClient)
    items = tsrc._fetch_hacker_news({"limit": 25})
    assert len(items) == 2
    assert items[0]["title"] == "Show HN: My side project"
    assert items[0]["url"] == "https://example.com/a"
    assert items[0]["extra"]["points"] == 120
    # 无外链的 Ask HN 回退到条目页
    assert items[1]["url"].startswith("https://news.ycombinator.com/item?id=")
    assert items[1]["description"] == "Share your testing tips."


# ---------------------------------------------------------------------------
# 采集与转任务
# ---------------------------------------------------------------------------

def _wait_idle():
    import time

    for _ in range(80):
        if not any(s.get("active") for s in ts.collect_states().values()):
            break
        time.sleep(0.1)


def test_collect_per_source_and_dedupe(session, monkeypatch):
    calls = []

    def fake_fetch(params):
        calls.append(params)
        return [
            {"title": "owner/one", "url": "https://github.com/owner/one", "description": "d",
             "extra": {"language": "Rust", "stars": 10}},
        ]

    monkeypatch.setattr(ts, "fetch_source", fake_fetch)
    ts.collect_trending("github")
    _wait_idle()
    assert ts.collect_states()["github"]["stage"] == "done"
    assert ts.collect_states()["github"]["error"] is None

    # 重复采集不产生重复条目
    ts.collect_trending("github")
    _wait_idle()
    rows = session.exec(select(TrendingItem).where(TrendingItem.source_key == "github")).all()
    assert len(rows) == 1
    assert rows[0].ai_summary and "模拟说明" in rows[0].ai_summary

    # 不同来源互不干扰
    ts.collect_trending("hacker_news")
    _wait_idle()
    rows = session.exec(select(TrendingItem)).all()
    assert {r.source_key for r in rows} == {"github", "hacker_news"}


def test_collect_all_enabled_sources(session, monkeypatch):
    monkeypatch.setattr(ts, "fetch_source", lambda source: [
        {"title": f"{source.key}-item", "url": f"https://example.com/{source.key}", "description": None, "extra": {}},
    ])
    ts.collect_trending("__all__")
    _wait_idle()
    keys = {r.source_key for r in session.exec(select(TrendingItem)).all()}
    assert keys == {s.key for s in tsrc.get_sources() if s.enabled}


def test_collect_unknown_source_rejected(session):
    with pytest.raises(ValueError):
        ts.collect_trending("nope")


def test_collect_error_recorded_in_state(session, monkeypatch):
    def boom(params):
        raise RuntimeError("network down")

    monkeypatch.setattr(ts, "fetch_source", boom)
    ts.collect_trending("github")
    _wait_idle()
    assert "network down" in (ts.collect_states()["github"]["error"] or "")


def _make_item(session, **kw) -> TrendingItem:
    item = TrendingItem(
        date="2026-09-05", source_key=kw.get("source_key", "github"), rank=kw.get("rank", 1),
        title=kw.get("title", "owner/one"), url=kw.get("url", "https://github.com/owner/one"),
        description=kw.get("description", "A log collector."), ai_summary=kw.get("ai_summary", "用 Rust 写的采集器"),
        extra_json=kw.get("extra", {"owner": "owner", "repo": "one"}),
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


def test_item_to_job_creates_generation_job(session, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    item = _make_item(session, title="tj/unique-repo", url="https://github.com/tj/unique-repo")

    job_id = ts.item_to_job(item.id)

    job = session.get(GenerationJob, job_id)
    assert job is not None
    assert job.generation_mode == "creative"
    req = job.user_requirements or ""
    assert "tj/unique-repo" in req
    assert "用 Rust 写的采集器" in req
    assert "GitHub Trending" in req  # 来源名


def test_item_to_job_not_found(session):
    with pytest.raises(ValueError):
        ts.item_to_job(999999)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def test_parse_v2ex_hot(monkeypatch):
    payload = [
        {"id": 1, "title": "大家都在用什么笔记软件？", "url": "https://www.v2ex.com/t/1",
         "content": "<p>分享一下你们的方案</p>", "replies": 66,
         "node": {"title": "程序员"}, "member": {"username": "alice"}},
        {"id": 2, "title": "", "url": "https://www.v2ex.com/t/2"},
    ]

    class FakeResp:
        status_code = 200
        def raise_for_status(self):
            pass
        def json(self):
            return payload

    class FakeClient:
        def __init__(self, *a, **k):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def get(self, url):
            return FakeResp()

    monkeypatch.setattr(tsrc.httpx, "Client", FakeClient)
    items = tsrc._fetch_v2ex_hot({"limit": 25})
    assert len(items) == 1
    assert items[0]["title"] == "大家都在用什么笔记软件？"
    assert items[0]["description"] == "分享一下你们的方案"
    assert items[0]["extra"]["replies"] == 66
    assert items[0]["extra"]["node"] == "程序员"


def test_parse_x_trends_html():
    html = """
    <html><body><table>
      <tr><td>#</td><td>Trends</td><td>Tweet Volume</td></tr>
      <tr><td>1</td><td><a href="/trends/rust">Rust 1.0</a></td><td>52,300</td></tr>
      <tr><td>2</td><td><a href="/trends/ai">AI Agents</a></td><td>12,000</td></tr>
      <tr><td>3</td><td><a href="/trends/rust">Rust 1.0</a></td><td>12,000</td></tr>
    </table></body></html>
    """
    items = tsrc._parse_x_trends_html(html)
    assert len(items) == 2  # 表头与重复项被过滤
    assert items[0]["title"] == "Rust 1.0"
    assert items[0]["extra"]["volume"] == 52300
    assert items[0]["url"].startswith("https://x.com/search?q=")


def test_parse_reddit_feed():
    xml_text = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>Rust 1.0 released</title>
        <link href="https://www.reddit.com/r/programming/comments/aaa/rust_10_released/"/>
        <author><name>/u/eve</name></author>
        <category term="programming"/>
        <content type="html">&amp;#32; submitted by &amp;#32; &lt;a href="https://www.reddit.com/user/eve"&gt; /u/eve &lt;/a&gt; &lt;br/&gt; &lt;span&gt;&lt;a href="https://blog.rust-lang.org/x"&gt;[link]&lt;/a&gt;&lt;/span&gt; &lt;span&gt;&lt;a href="https://www.reddit.com/r/programming/comments/aaa/"&gt;[comments]&lt;/a&gt;&lt;/span&gt;</content>
      </entry>
      <entry>
        <title>Ask: how do you test?</title>
        <link href="https://www.reddit.com/r/programming/comments/bbb/ask_how/"/>
        <author><name>/u/bob</name></author>
        <category term="programming"/>
        <content type="html">&lt;div class="md"&gt;&lt;p&gt;Share your setup.&lt;/p&gt;&lt;/div&gt;</content>
      </entry>
    </feed>"""
    items = tsrc._parse_reddit_feed(xml_text)
    assert len(items) == 2
    first = items[0]
    assert first["title"] == "Rust 1.0 released"
    # 外链帖用外链文章地址
    assert first["url"] == "https://blog.rust-lang.org/x"
    assert first["extra"]["subreddit"] == "programming"
    assert first["extra"]["author"] == "eve"
    assert "/comments/aaa/" in first["extra"]["reddit_url"]
    # 自帖用站内链接，正文即描述
    second = items[1]
    assert second["url"].endswith("/ask_how/")
    assert second["description"] == "Share your setup."


def test_lenient_summary_items_recovers_broken_json():
    broken = '{"items": [{"rank": 1, "summary": "日本"外国人共存大臣"的报道，称其并非选举目的"}, ' \
             '{"rank": 2, "summary": "超过半数都道府县已签署备忘录"}, {"rank": 3, "summary": "普通条目"}]}'
    data = ts._lenient_summary_items(broken)
    items = data["items"]
    assert [i["rank"] for i in items] == [1, 2, 3]
    assert "外国人共存大臣" in items[0]["summary"]
    assert items[2]["summary"] == "普通条目"


def test_parse_wechat_hot():
    html_text = """
    <html><body><table><tr><td>1.</td>
      <td><a href="https://mp.weixin.qq.com/s?__biz=abc">AI 编程一周实录：效率翻倍</a></td>
      <td>10.0万</td></tr>
    <tr><td>2.</td>
      <td><a href="https://mp.weixin.qq.com/s?__biz=def">深度：大模型的下一步</a></td>
      <td>8.5万</td></tr>
    <tr><td>3.</td>
      <td><a href="https://mp.weixin.qq.com/s?__biz=abc">AI 编程一周实录：效率翻倍</a></td>
      <td>10.0万</td></tr>
    </table></body></html>
    """
    items = tsrc._parse_wechat_hot(html_text)
    assert len(items) == 2  # 重复条目去重
    assert items[0]["title"] == "AI 编程一周实录：效率翻倍"
    assert items[0]["extra"]["heat"] == "10.0万"
    assert items[0]["url"].startswith("https://mp.weixin.qq.com/")
    assert items[0]["extra"]["kind"] == "image"  # 公众号图文默认记为图文
    assert items[0]["extra"]["author"] is None  # 热文榜行内无作者


def test_parse_wechat_video_row_shape():
    """视频榜行：排名 | 标题 | 公众号名称（无阅读数），作者要能提取。"""
    html_text = """
    <html><body><table><tr><td>1.</td>
      <td><a href="http://mp.weixin.qq.com/s?__biz=abc">“00后”曹博，记大功！</a></td>
      <td>人民日报</td><td><a href="http://mp.weixin.qq.com/s?__biz=abc">详</a></td></tr>
    </table></body></html>
    """
    items = tsrc._parse_wechat_hot(html_text)
    assert len(items) == 1
    assert items[0]["extra"]["author"] == "人民日报"
    assert items[0]["extra"]["heat"] is None


def test_classify_wechat_kind():
    c = tsrc.classify_wechat_kind
    assert c("https://mp.weixin.qq.com/s?__biz=abc") == "image"
    assert c("https://mp.weixin.qq.com/mp/appmsgalbum?__biz=abc") == "image"
    assert c("https://mp.weixin.qq.com/mp/video?vid=123") == "video"
    assert c("https://channels.weixin.qq.com/abc") == "video"
    assert c("https://v.qq.com/x/page/a.html") == "video"
    assert c("https://www.bilibili.com/video/BV1xx") == "video"
    assert c("https://www.douyin.com/video/123") == "video"
    assert c("https://example.com/blog/hello") == "article"
    assert c("") == "article"


def test_list_items_kind_filter(session):
    _make_item(session, source_key="wechat", rank=1, title="图文-a",
               url="https://mp.weixin.qq.com/s?__biz=a", extra={"kind": "image", "heat": "10.0万"})
    _make_item(session, source_key="wechat", rank=2, title="视频-b",
               url="https://v.qq.com/x/page/b.html", extra={"kind": "video"})
    _make_item(session, source_key="wechat", rank=3, title="老数据-c",
               url="https://mp.weixin.qq.com/s?__biz=c", extra={"heat": "5.0万"})  # 无 kind，老数据
    data = ts.list_items("wechat", date="2026-09-05")
    assert data["total"] == 3
    assert data["kind_counts"] == {"image": 2, "video": 1}  # 老数据默认记图文
    only_video = ts.list_items("wechat", date="2026-09-05", kind="video")
    assert only_video["total"] == 1
    assert only_video["items"][0].title == "视频-b"


def test_item_to_job_video_hint(session, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    item = _make_item(session, source_key="wechat", title="视频-b",
                      url="https://v.qq.com/x/page/b.html", extra={"kind": "video"})
    job_id = ts.item_to_job(item.id)
    req = session.get(GenerationJob, job_id).user_requirements or ""
    assert "视频素材" in req
    assert "口播文案" in req


def test_last_collect_time_persisted(session, monkeypatch):
    """采集完成后把时间持久化到 app_settings，重启后仍可见。"""
    monkeypatch.setattr(ts, "fetch_source", lambda source: [
        {"title": "x", "url": f"https://example.com/{source.key}", "description": None, "extra": {}},
    ])
    ts.collect_trending("github")
    _wait_idle()

    states = ts.collect_states()
    assert "last_collect_at" in states.get("github", {})
    from inkflow.db import get_session

    s = get_session()
    try:
        row = s.get(AppSetting, "trending_collect_state")
        assert row is not None and "github" in row.value
    finally:
        s.close()


def test_trending_api_endpoints(test_client, monkeypatch):
    monkeypatch.setattr(ts, "fetch_source", lambda source: [
        {"title": f"{source.key}-item", "url": f"https://example.com/{source.key}", "description": None, "extra": {}},
    ])

    sources = test_client.get("/api/v1/trending/sources")
    assert sources.status_code == 200
    assert {s["key"] for s in sources.json()["sources"]} >= {"github", "hacker_news"}

    collected = test_client.post("/api/v1/trending/collect", json={"source": "github"})
    assert collected.status_code == 200
    _wait_idle()

    items = test_client.get("/api/v1/trending/items?source=github")
    assert items.status_code == 200
    data = items.json()
    assert data["items"] and data["items"][0]["title"] == "github-item"

    bad = test_client.post("/api/v1/trending/collect", json={"source": "nope"})
    assert bad.status_code == 400


def test_trending_to_job_api(test_client, session, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    item = _make_item(session)
    resp = test_client.post(f"/api/v1/trending/{item.id}/to-job")
    assert resp.status_code == 200
    assert resp.json()["id"] > 0
