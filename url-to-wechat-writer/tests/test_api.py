from sqlmodel import select


def test_get_index(test_client):
    resp = test_client.get("/")
    assert resp.status_code == 200


def test_get_jobs(test_client):
    resp = test_client.get("/jobs")
    assert resp.status_code == 200


def test_create_job(test_client):
    resp = test_client.post(
        "/jobs",
        data={"url": "https://example.com/test"},
        follow_redirects=False,
    )
    assert resp.status_code in (303, 307)
    assert "/jobs/" in resp.headers["location"]


def test_get_api_jobs(test_client):
    resp = test_client.get("/api/jobs")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)


def test_delete_job_api(test_client, monkeypatch):
    monkeypatch.setattr("app.services.job_service.enqueue", lambda *a, **k: None)
    resp = test_client.post(
        "/jobs",
        data={"url": "https://example.com/delete-me"},
        follow_redirects=False,
    )
    job_id = int(resp.headers["location"].rstrip("/").split("/")[-1])

    deleted = test_client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200
    assert deleted.json()["ok"] is True

    assert all(j["id"] != job_id for j in test_client.get("/api/jobs").json())

    missing = test_client.delete("/api/jobs/999999")
    assert missing.status_code == 404


def test_style_import_prompt_updates_endpoint(test_client):
    resp = test_client.post("/api/style-import/prompt-updates", json={
        "style_rules": ["句尾省略句号"],
        "category": "tech_share",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert set(data["prompt_updates"].keys()) == {"section", "outline", "titles", "rewrite"}
    assert "句尾省略句号" in data["prompt_updates"]["section"]

    bad = test_client.post("/api/style-import/prompt-updates", json={
        "style_rules": ["句尾省略句号"],
        "category": "unknown_cat",
    })
    assert bad.status_code == 400

    empty = test_client.post("/api/style-import/prompt-updates", json={
        "style_rules": [],
        "category": "",
    })
    assert empty.status_code == 400


def test_style_import_apply_endpoint(test_client):
    resp = test_client.post("/api/style-import/apply", json={
        "style_rules": ["端点测试规则"],
        "prompt_updates": {"section": "端点优化后的 section"},
        "category": "hot_news",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["added_rules"] == ["端点测试规则"]
    assert data["updated_prompts"][0]["name"] == "section"

    bad = test_client.post("/api/style-import/apply", json={})
    assert bad.status_code == 400


def test_regenerate_job_api(test_client, session, monkeypatch):
    monkeypatch.setattr("app.services.job_service.enqueue", lambda *a, **k: None)
    from app.models import FetchStatus, GenerationJob, JobStatus, Source, SourceType, TitleCandidate
    from tests.conftest import _unique_hash

    source = Source(
        url="https://example.com/regenerate",
        url_hash=_unique_hash("api", "reg"),
        source_type=SourceType.blog.value,
        fetch_status=FetchStatus.fetched.value,
        raw_html="<html><body><p>content</p></body></html>",
        raw_text="content",
    )
    session.add(source)
    session.commit()
    job = GenerationJob(source_id=source.id, status=JobStatus.done.value, article_markdown="# 旧文章")
    session.add(job)
    session.commit()
    session.add(TitleCandidate(job_id=job.id, text="旧标题", style="通用", score=7.0))
    session.commit()

    resp = test_client.post(f"/jobs/{job.id}/regenerate", follow_redirects=False)
    assert resp.status_code == 303
    assert f"/jobs/{job.id}" in resp.headers["location"]

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    assert job.status == JobStatus.queued.value
    assert job.article_markdown is None
    titles = session.exec(
        select(TitleCandidate).where(TitleCandidate.job_id == job.id)
    ).all()
    assert titles == []


def test_get_api_articles(test_client):
    resp = test_client.get("/api/articles")
    assert resp.status_code == 200


def test_get_api_style_rules(test_client):
    resp = test_client.get("/api/style-rules")
    assert resp.status_code == 200


def test_run_evolution_api(test_client):
    resp = test_client.post("/evolution/run", data={"limit": "10"})
    assert resp.status_code == 200
    data = resp.json()
    assert "id" in data


def test_get_api_evolution(test_client):
    resp = test_client.get("/api/evolution")
    assert resp.status_code == 200


def test_get_articles_page(test_client):
    resp = test_client.get("/articles")
    assert resp.status_code == 200


def test_get_settings_page(test_client):
    resp = test_client.get("/settings")
    assert resp.status_code == 200


def test_get_prompts_page(test_client):
    resp = test_client.get("/settings/prompts")
    assert resp.status_code == 200


def test_get_api_prompts(test_client):
    resp = test_client.get("/api/prompts")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_get_api_prompts_files(test_client):
    resp = test_client.get("/api/prompts/files")
    assert resp.status_code == 200
    data = resp.json()
    assert "understand" in data
    assert data["understand"]
    assert "section" in data


def test_prompt_crud_and_activation(test_client):
    created = test_client.post(
        "/api/prompts",
        data={"name": "understand", "content": "DB 自定义理解提示词"},
    )
    assert created.status_code == 200
    t = created.json()
    assert t["name"] == "understand"
    assert t["active"] is False
    pid = t["id"]

    edited = test_client.post(
        f"/api/prompts/{pid}/edit",
        data={"content": "DB 自定义理解提示词 v2"},
    )
    assert edited.status_code == 200
    assert edited.json()["content"] == "DB 自定义理解提示词 v2"

    activated = test_client.post(f"/api/prompts/{pid}/activate")
    assert activated.status_code == 200
    assert activated.json()["ok"] is True

    deleted = test_client.post(f"/api/prompts/{pid}/delete")
    assert deleted.status_code == 400

    from sqlmodel import select

    from app.database import get_session
    from app.models import PromptTemplate

    s = get_session()
    try:
        t_after = s.exec(select(PromptTemplate).where(PromptTemplate.id == pid)).first()
    finally:
        s.close()
    assert t_after.active is True

    deleted2 = test_client.post(f"/api/prompts/{pid}/delete")
    assert deleted2.status_code == 400  # active template cannot be deleted

    s = get_session()
    try:
        s.delete(s.exec(select(PromptTemplate).where(PromptTemplate.id == pid)).first())
        s.commit()
    finally:
        s.close()


def test_prompt_category_scoped_activation(test_client):
    from sqlmodel import select

    from app.database import get_session
    from app.models import PromptTemplate

    g = test_client.post("/api/prompts", data={"name": "section", "content": "全局模板", "category": ""}).json()
    c1 = test_client.post("/api/prompts", data={"name": "section", "content": "技术分享模板", "category": "tech_share"}).json()
    c2 = test_client.post("/api/prompts", data={"name": "section", "content": "技术分享模板 v2", "category": "tech_share"}).json()

    # Per-category versioning starts at v1
    assert c1["version"] == 1
    assert c2["version"] == 2

    test_client.post(f"/api/prompts/{g['id']}/activate")
    test_client.post(f"/api/prompts/{c1['id']}/activate")
    test_client.post(f"/api/prompts/{c2['id']}/activate")

    session = get_session()
    section_tpls = session.exec(select(PromptTemplate).where(PromptTemplate.name == "section")).all()
    session.close()
    active_cats = {t.category: t.version for t in section_tpls if t.active}
    # One active global + one active per category (scoped)
    assert active_cats[None] == g["version"]
    assert active_cats["tech_share"] == c2["version"]
    # The global one was not deactivated by category activations
    assert None in active_cats


def test_prompt_version_increment(test_client):
    r1 = test_client.post("/api/prompts", data={"name": "titles", "content": "v1 标题提示词"}).json()
    r2 = test_client.post("/api/prompts", data={"name": "titles", "content": "v2 标题提示词"}).json()
    assert r1["version"] == 1
    assert r2["version"] == 2

    from sqlmodel import select

    from app.database import get_session
    from app.models import PromptTemplate
    s = get_session()
    try:
        for t in s.exec(select(PromptTemplate).where(PromptTemplate.name == "titles")).all():
            s.delete(t)
        s.commit()
    finally:
        s.close()


def test_prompt_create_empty_rejected(test_client):
    resp = test_client.post("/api/prompts", data={"name": " ", "content": " "})
    assert resp.status_code == 400
    resp2 = test_client.post("/api/prompts", data={"name": "understand", "content": ""})
    assert resp2.status_code in (400, 422)


def test_load_template_db_takes_precedence(session):
    from sqlmodel import select

    from app.models import PromptTemplate
    from app.services.generator import _load_template

    session.add(PromptTemplate(name="outline", version=1, content="DB-OUTLINE {{ summary }} 提示词", active=True))
    session.commit()

    try:
        tpl = _load_template("outline")
        rendered = tpl.render(article_title="测试", summary="摘要")
        assert "DB-OUTLINE" in rendered
        assert "摘要" in rendered
    finally:
        for t in session.exec(select(PromptTemplate).where(PromptTemplate.name == "outline")).all():
            session.delete(t)
        session.commit()


def test_get_job_not_found(test_client):
    resp = test_client.get("/jobs/999999")
    assert resp.status_code == 404


def test_job_select_title(test_client):
    create_resp = test_client.post("/jobs", data={"url": "https://example.com/title-test"})
    job_id = create_resp.headers.get("location", "/jobs/1").split("/")[-1]
    # Use GET on the job detail page which shows title selection
    resp = test_client.get(f"/jobs/{job_id}")
    assert resp.status_code == 200


def test_select_title_and_save_final_with_form_body(test_client, session, monkeypatch):
    """htmx/浏览器表单参数在 body，select-title 与 save-final 都要能收到，
    保存后本地导出文件名应使用选中的标题。"""
    from pathlib import Path

    from app.models import GenerationJob, TitleCandidate

    monkeypatch.setattr("app.services.job_service.enqueue", lambda *a, **k: None)
    resp = test_client.post(
        "/jobs", data={"url": "https://example.com/title-flow"}, follow_redirects=False
    )
    job_id = int(resp.headers["location"].rstrip("/").split("/")[-1])

    tc = TitleCandidate(job_id=job_id, text="我要的标题")
    session.add(tc)
    session.commit()
    session.refresh(tc)

    # 选标题：body 表单提交
    r = test_client.post(
        f"/jobs/{job_id}/select-title", data={"title_id": str(tc.id)}, follow_redirects=False
    )
    assert r.status_code == 303

    job = session.get(GenerationJob, job_id)
    assert job.selected_title_id == tc.id

    # 保存最终稿：body 表单提交内容 + 标题，本地文件用选中标题命名
    r2 = test_client.post(
        f"/jobs/{job_id}/save-final",
        data={"final_content": "# 我要的标题\n\n正文", "selected_title_id": str(tc.id)},
        follow_redirects=False,
    )
    assert r2.status_code == 303

    session.refresh(job)
    assert job.final_content == "# 我要的标题\n\n正文"
    assert job.selected_title_id == tc.id
    out = Path(job.exported_file_path)
    assert out.name == "我要的标题.md"
    assert out.exists()


def test_save_final_without_title_keeps_selected_title(test_client, session, monkeypatch):
    """未勾选新标题时保存最终稿，不应清掉之前选中的标题。"""
    from pathlib import Path

    from app.models import GenerationJob, TitleCandidate

    monkeypatch.setattr("app.services.job_service.enqueue", lambda *a, **k: None)
    resp = test_client.post(
        "/jobs", data={"url": "https://example.com/title-keep"}, follow_redirects=False
    )
    job_id = int(resp.headers["location"].rstrip("/").split("/")[-1])

    tc = TitleCandidate(job_id=job_id, text="已选标题")
    session.add(tc)
    session.commit()
    session.refresh(tc)

    test_client.post(
        f"/jobs/{job_id}/select-title", data={"title_id": str(tc.id)}, follow_redirects=False
    )
    job = session.get(GenerationJob, job_id)
    assert job.selected_title_id == tc.id

    test_client.post(
        f"/jobs/{job_id}/save-final", data={"final_content": "# 正文"}, follow_redirects=False
    )

    session.refresh(job)
    assert job.selected_title_id == tc.id
    assert job.final_content == "# 正文"
    assert Path(job.exported_file_path).name == "已选标题.md"


def test_markdown_to_html():
    from app.utils import markdown_to_wechat_html
    html = markdown_to_wechat_html("# Hello\n\nSome **bold** text and `code`.\n\n> A quote")
    assert "style=" in html
    assert "<strong>" in html
    assert "<blockquote" in html


def test_markdown_to_html_renders_images():
    from app.utils import markdown_to_wechat_html
    html = markdown_to_wechat_html("## 开始\n\n![配图](/images/job_1/img_001.png)")
    assert '<img src="/images/job_1/img_001.png"' in html
    assert "alt=\"配图\"" in html
