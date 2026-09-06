"""/api/v1 契约测试：任务全流程、风格工场、设置。"""
from pathlib import Path
from sqlmodel import select

from inkflow.models import GenerationJob, TitleCandidate
from tests.conftest import _unique_hash


# ---------------------------------------------------------------------------
# 元信息 & 健康
# ---------------------------------------------------------------------------

def test_health(test_client):
    assert test_client.get("/api/v1/health").json() == {"ok": True}


def test_meta_exposes_constants(test_client):
    data = test_client.get("/api/v1/meta").json()
    assert {c["key"] for c in data["categories"]} >= {"tech_share", "github_repo"}
    assert {s["key"] for s in data["source_types"]} == {"github", "blog", "twitter"}
    assert data["job_steps"][0]["key"] == "queued"
    assert {m["key"] for m in data["generation_modes"]} == {"creative", "faithful"}


# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------

def _create_job(test_client, url="https://example.com/api-test", **kwargs):
    resp = test_client.post("/api/v1/jobs", json={"url": url, **kwargs})
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_create_and_get_job(test_client, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    job_id = _create_job(test_client)

    detail = test_client.get(f"/api/v1/jobs/{job_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["id"] == job_id
    assert data["url"] == "https://example.com/api-test"
    assert data["status"] in ("queued", "processing", "done")
    assert "progress" in data

    listing = test_client.get("/api/v1/jobs").json()
    assert listing["total"] >= 1
    assert any(j["id"] == job_id for j in listing["items"])


def test_create_job_validates_mode(test_client):
    resp = test_client.post("/api/v1/jobs", json={"url": "https://example.com/x", "generation_mode": "bad"})
    assert resp.status_code == 422
    assert "detail" in resp.json()


def test_get_job_not_found(test_client):
    resp = test_client.get("/api/v1/jobs/999999")
    assert resp.status_code == 404
    assert "detail" in resp.json()


def test_delete_job_api(test_client, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    job_id = _create_job(test_client, url="https://example.com/delete-me")

    deleted = test_client.delete(f"/api/v1/jobs/{job_id}")
    assert deleted.status_code == 200
    assert deleted.json()["ok"] is True
    assert all(j["id"] != job_id for j in test_client.get("/api/v1/jobs").json()["items"])

    missing = test_client.delete("/api/v1/jobs/999999")
    assert missing.status_code == 404


def test_select_title_and_save_final_via_api(test_client, session, monkeypatch):
    """选标题 → 保存终稿 → 导出文件用选中标题命名。"""
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    job_id = _create_job(test_client, url="https://example.com/title-flow")

    tc = TitleCandidate(job_id=job_id, text="我要的标题")
    session.add(tc)
    session.commit()
    session.refresh(tc)

    r = test_client.put(f"/api/v1/jobs/{job_id}/title", json={"title_id": tc.id})
    assert r.status_code == 200

    job = session.get(GenerationJob, job_id)
    assert job.selected_title_id == tc.id

    r2 = test_client.put(
        f"/api/v1/jobs/{job_id}/content",
        json={"content": "# 我要的标题\n\n正文", "selected_title_id": tc.id},
    )
    assert r2.status_code == 200

    session.refresh(job)
    assert job.final_content == "# 我要的标题\n\n正文"
    out = Path(job.exported_file_path)
    assert out.name == "我要的标题.md"
    assert out.exists()


def test_save_final_without_title_keeps_selected_title(test_client, session, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    job_id = _create_job(test_client, url="https://example.com/title-keep")

    tc = TitleCandidate(job_id=job_id, text="已选标题")
    session.add(tc)
    session.commit()
    session.refresh(tc)

    test_client.put(f"/api/v1/jobs/{job_id}/title", json={"title_id": tc.id})
    test_client.put(f"/api/v1/jobs/{job_id}/content", json={"content": "# 正文"})

    job = session.get(GenerationJob, job_id)
    session.refresh(job)
    assert job.selected_title_id == tc.id
    assert Path(job.exported_file_path).name == "已选标题.md"


def test_rewrite_section_via_api(test_client, session):
    from inkflow.models import FetchStatus, JobStatus, Source, SourceType

    source = Source(
        url="https://example.com/rewrite", url_hash=_unique_hash("api", "rw"),
        source_type=SourceType.blog.value, fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()
    job = GenerationJob(
        source_id=source.id, status=JobStatus.done.value, generation_mode="creative",
        understand_json={"category": "tech_share"},
        sections_json=[{"id": "article-1", "title": "", "content": "## 开头\n\n原始内容"}],
        article_markdown="## 开头\n\n原始内容",
        images_json=[],
    )
    session.add(job)
    session.commit()

    resp = test_client.post(f"/api/v1/jobs/{job.id}/rewrite", json={
        "section_id": "article-1", "instruction": "改得更口语化",
    })
    assert resp.status_code == 200
    data = resp.json()
    # mock provider 的 rewrite 返回 prompt 前 200 字，内容确实变了
    assert data["article_markdown"] != "## 开头\n\n原始内容"

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    assert job.article_markdown == data["article_markdown"]


def test_feedback_via_api(test_client, session):
    from inkflow.models import FetchStatus, JobStatus, Source, SourceType

    source = Source(
        url="https://example.com/fb", url_hash=_unique_hash("api", "fb"),
        source_type=SourceType.blog.value, fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()
    job = GenerationJob(source_id=source.id, status=JobStatus.done.value,
                        article_markdown="# 原稿", article_html="<p>原稿</p>")
    session.add(job)
    session.commit()

    resp = test_client.post(f"/api/v1/jobs/{job.id}/feedback", json={
        "rating": 9, "comment": "不错", "content": "# 改后",
    })
    assert resp.status_code == 200
    assert resp.json()["diff"]["similarity_ratio"] < 1.0

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    assert job.rating == 9
    assert job.final_content == "# 改后"


def test_regenerate_via_api(test_client, session, monkeypatch):
    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    job = GenerationJob(source_id=1, status="done", article_markdown="# 旧")
    session.add(job)
    session.commit()

    resp = test_client.post(f"/api/v1/jobs/{job.id}/regenerate")
    assert resp.status_code == 200

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    assert job.status == "queued"
    assert job.article_markdown is None


# ---------------------------------------------------------------------------
# 风格工场
# ---------------------------------------------------------------------------

def test_style_rules_crud(test_client, session):
    created = test_client.post("/api/v1/style/rules", json={"rule": "API 测试规则", "category": "tech_share"})
    assert created.status_code == 200
    rule = created.json()
    assert rule["enabled"] is True

    updated = test_client.patch(f"/api/v1/style/rules/{rule['id']}", json={"enabled": False})
    assert updated.json()["enabled"] is False

    listed = test_client.get("/api/v1/style/rules").json()["items"]
    assert any(r["id"] == rule["id"] and r["enabled"] is False for r in listed)

    deleted = test_client.delete(f"/api/v1/style/rules/{rule['id']}")
    assert deleted.status_code == 200

    empty = test_client.post("/api/v1/style/rules", json={"rule": "  "})
    assert empty.status_code == 400


def test_evolution_api(test_client):
    run = test_client.post("/api/v1/style/evolution")
    assert run.status_code == 200
    assert "rules_added" in run.json()

    runs = test_client.get("/api/v1/style/evolution").json()["items"]
    assert isinstance(runs, list)


def test_extract_apply_api(test_client):
    resp = test_client.post("/api/v1/style/extract/apply", json={
        "style_rules": ["API 提炼规则"], "category": "tech_share",
    })
    assert resp.status_code == 200
    assert resp.json()["added_rules"] == ["API 提炼规则"]

    bad = test_client.post("/api/v1/style/extract/apply", json={"style_rules": [], "category": "bad"})
    assert bad.status_code == 400


def test_corpus_import_and_list(test_client, tmp_path):
    d = tmp_path / "corpus"
    d.mkdir()
    (d / "a.md").write_text("# 语料 A\n\n这是语料 A 的正文内容。")

    resp = test_client.post("/api/v1/style/corpus/import", json={"directory": str(d)})
    assert resp.status_code == 200
    assert resp.json()["imported"] == 1

    items = test_client.get("/api/v1/style/corpus").json()["items"]
    assert any(i["title"] == "语料 A" for i in items)


# ---------------------------------------------------------------------------
# 设置
# ---------------------------------------------------------------------------

def test_settings_reveal_secret(test_client):
    """secret 配置支持按需查看明文；非 secret 键拒绝。"""
    test_client.post("/api/v1/settings", json={"config": {"GITHUB_TOKEN": "ghp_visible_token"}})
    r = test_client.get("/api/v1/settings/reveal/GITHUB_TOKEN")
    assert r.status_code == 200
    assert r.json()["value"] == "ghp_visible_token"

    bad = test_client.get("/api/v1/settings/reveal/LLM_MODEL")
    assert bad.status_code == 400

    unknown = test_client.get("/api/v1/settings/reveal/NOPE")
    assert unknown.status_code == 400

    test_client.post("/api/v1/settings/reset")


def test_settings_get_and_save(test_client):
    data = test_client.get("/api/v1/settings").json()
    assert set(data["groups"]) >= {"ai", "fetch", "generate"}
    spec_keys = {s["key"] for s in data["specs"]}
    assert "LLM_API_KEY" in spec_keys
    assert data["config"]["LLM_API_KEY"]["configured"] in (True, False)

    saved = test_client.post("/api/v1/settings", json={"config": {"LLM_MODEL": "test-model"}})
    assert saved.status_code == 200
    assert saved.json()["config"]["LLM_MODEL"] == "test-model"

    cleared = test_client.post("/api/v1/settings", json={"config": {"LLM_MODEL": ""}})
    assert cleared.json()["config"]["LLM_MODEL"] != "test-model"


def test_settings_save_empty_secret_keeps_existing(test_client):
    test_client.post("/api/v1/settings", json={"config": {"LLM_API_KEY": "sk-secret"}})
    saved = test_client.post("/api/v1/settings", json={"config": {"LLM_API_KEY": ""}})
    cfg = saved.json()["config"]["LLM_API_KEY"]
    assert cfg["configured"] is True
    assert "sk-secret" not in cfg["masked"]


def test_settings_reset(test_client):
    test_client.post("/api/v1/settings", json={"config": {"LLM_MODEL": "x-model", "REQUEST_TIMEOUT": "9"}})
    reset = test_client.post("/api/v1/settings/reset")
    assert reset.status_code == 200
    assert reset.json()["cleared"] >= 1
    assert reset.json()["config"]["LLM_MODEL"] != "x-model"


def test_settings_test_endpoint(test_client):
    resp = test_client.post("/api/v1/settings/test", json={"target": "llm", "config": {}})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True  # mock provider

    bad = test_client.post("/api/v1/settings/test", json={"target": "nope"})
    assert bad.status_code == 422


def test_model_catalog_api(test_client):
    catalog = test_client.get("/api/v1/settings/model-catalog").json()
    keys = {p["key"] for p in catalog["providers"]}
    assert {"sensenova", "deepseek", "zhipu", "openai"} <= keys


def test_prompts_api_roundtrip(test_client):
    items = test_client.get("/api/v1/settings/prompts").json()["items"]
    names = {i["name"] for i in items}
    assert {"understand", "outline", "article", "titles"} <= names

    original = test_client.get("/api/v1/settings/prompts/titles").json()["content"]
    try:
        saved = test_client.put("/api/v1/settings/prompts/titles", json={"content": original + "\n{# 测试追加 #}"})
        assert saved.status_code == 200
        now = test_client.get("/api/v1/settings/prompts/titles").json()["content"]
        assert now == original + "\n{# 测试追加 #}"
    finally:
        test_client.put("/api/v1/settings/prompts/titles", json={"content": original})

    empty = test_client.put("/api/v1/settings/prompts/titles", json={"content": "  "})
    assert empty.status_code == 400

    unknown = test_client.get("/api/v1/settings/prompts/nope")
    assert unknown.status_code == 400


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------

def test_deai_rewrite_api(test_client, session, monkeypatch):
    """手动「去 AI 味」：改写正文并重组；忠实译模式拒绝。"""
    from inkflow.models import FetchStatus, JobStatus, Source, SourceType

    monkeypatch.setattr("inkflow.services.jobs.enqueue", lambda *a, **k: None)
    source = Source(
        url="https://example.com/deai", url_hash=_unique_hash("api", "deai"),
        source_type=SourceType.blog.value, fetch_status=FetchStatus.fetched.value,
    )
    session.add(source)
    session.commit()
    job = GenerationJob(
        source_id=source.id, status=JobStatus.done.value, generation_mode="creative",
        understand_json={"category": "tech_share"},
        sections_json=[{"id": "article-1", "title": "", "content": "## 开头引入\n\n原始内容"}],
        article_markdown="## 开头引入\n\n原始内容",
        images_json=[],
    )
    session.add(job)
    session.commit()

    resp = test_client.post(f"/api/v1/jobs/{job.id}/deai")
    assert resp.status_code == 200
    # mock deai 的输出带（已去 AI 味）标记
    assert "（已去 AI 味）" in resp.json()["article_markdown"]

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    assert "（已去 AI 味）" in (job.article_markdown or "")

    # 忠实译模式拒绝
    fjob = GenerationJob(source_id=source.id, status=JobStatus.done.value, generation_mode="faithful",
                         sections_json=[{"id": "faithful-1", "title": "x", "content": "y"}])
    session.add(fjob)
    session.commit()
    bad = test_client.post(f"/api/v1/jobs/{fjob.id}/deai")
    assert bad.status_code == 400


def test_render_wechat_api(test_client):
    """预览与「复制到公众号」共用的渲染接口：Markdown → 内联样式 HTML。"""
    resp = test_client.post("/api/v1/render/wechat", json={
        "content": "## 标题\n\n**加粗** 和 [链接](https://example.com)"
    })
    assert resp.status_code == 200
    html = resp.json()["html"]
    assert "<h2" in html and "style=" in html
    assert "<strong" in html
    assert 'href="https://example.com"' in html

    empty = test_client.post("/api/v1/render/wechat", json={"content": ""})
    assert empty.status_code == 200

    # 分隔线转品牌分隔符，不再残留字面 ---
    hr = test_client.post("/api/v1/render/wechat", json={"content": "第一段\n\n---\n\n第二段"})
    hr_html = hr.json()["html"]
    assert "---" not in hr_html
    assert "border-top" in hr_html

    # 品牌主题色应用到标题竖条/加粗
    themed = test_client.post("/api/v1/render/wechat", json={"content": "## 小节\n\n**重点**"})
    t_html = themed.json()["html"]
    assert "border-left:4px solid #6366f1" in t_html
    assert '<strong style="color:#6366f1;">' in t_html

    # 表格：品牌色表头 + 对齐 + 斑马纹，不再残留原始 Markdown
    table = test_client.post("/api/v1/render/wechat", json={
        "content": "| 方案 | 成本 |\n| :--- | ---: |\n| **Ponytail** | -20% |\n| caveman | +7% |"
    })
    t2 = table.json()["html"]
    assert "<table" in t2 and "<th" in t2 and "<td" in t2
    assert "border-collapse" in t2
    assert "text-align:right" in t2
    assert "|---|" not in t2 and "**" not in t2


def test_markdown_to_html():
    from inkflow.services.pipeline.assemble import markdown_to_wechat_html

    html = markdown_to_wechat_html("# Hello\n\nSome **bold** text and `code`.\n\n> A quote")
    assert "style=" in html
    assert "<strong" in html
    assert "<blockquote" in html


def test_markdown_to_html_renders_images():
    from inkflow.services.pipeline.assemble import markdown_to_wechat_html

    html = markdown_to_wechat_html("## 开始\n\n![配图](/images/job_1/img_001.png)")
    assert '<img src="/images/job_1/img_001.png"' in html
    assert "alt=\"配图\"" in html
