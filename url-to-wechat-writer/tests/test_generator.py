from sqlmodel import Session, select

from app.config import settings
from app.models import FetchStatus, GenerationJob, JobStatus, PromptTemplate, Source, SourceType, TitleCandidate
from app.services.generator import GeneratorService, _load_template, _resolve_template
from tests.conftest import _unique_hash


def _make_test_data(session: Session):
    hash_val = _unique_hash("gen", "test1")
    source = Source(
        url="https://example.com/article",
        url_hash=hash_val,
        source_type=SourceType.blog.value,
        fetch_status=FetchStatus.fetched.value,
        raw_html="<html><head><title>Test Title</title></head><body><p>Hello world content here.</p></body></html>",
        raw_text="Hello world content here. This is a test article about something interesting.",
        metadata_json={"method": "test"},
    )
    session.add(source)
    session.commit()

    job = GenerationJob(source_id=source.id, status=JobStatus.queued.value)
    session.add(job)
    session.commit()

    return source, job


def test_generator_process_job(session):
    source, job = _make_test_data(session)
    GeneratorService().process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert job.status == JobStatus.done.value or job.status == JobStatus.failed.value
    assert job.article_markdown is not None
    assert job.article_html is not None
    assert job.understand_json is not None
    assert len(job.sections_json) > 0
    assert job.understand_json.get("category") == "tech_share"


def test_generator_titles(session):
    source, job = _make_test_data(session)
    GeneratorService().process_job(job.id)

    titles = session.exec(
        select(TitleCandidate).where(TitleCandidate.job_id == job.id)
    ).all()
    assert len(titles) >= 10


def test_generator_retrieve_article(session):
    source, job = _make_test_data(session)
    GeneratorService().process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert len(job.sections_json) == 1
    assert job.sections_json[0]["id"] == "article-1"
    assert job.sections_json[0]["content"].startswith("##")


def test_clean_section_removes_repeated_title():
    svc = GeneratorService()
    content = "## 核心脚本：防损坏\n\n正文第一段。\n\n## 核心脚本：防损坏\n\n正文第二段。"
    cleaned = svc._clean_section(content, "核心脚本：防损坏")
    assert "## 核心脚本：防损坏" not in cleaned
    assert cleaned.startswith("正文第一段")
    assert "正文第二段" in cleaned


def test_clean_section_keeps_plain_content():
    svc = GeneratorService()
    content = "## 小标题\n\n这是正常段落内容。"
    cleaned = svc._clean_section(content, "主段落标题")
    assert cleaned.startswith("## 小标题")
    assert "这是正常段落内容" in cleaned


def test_clean_section_removes_bare_title_first_line():
    svc = GeneratorService()
    content = "行动建议：构建完整的灾难恢复体系\n\n正文从这里开始。"
    cleaned = svc._clean_section(content, "行动建议：构建完整的灾难恢复体系")
    assert not cleaned.startswith("行动建议")
    assert cleaned.startswith("正文从这里开始")


def test_update_job_progress_writes_steps(session):
    from app.services.generator import update_job_progress, JOB_STEPS

    job = GenerationJob(source_id=1, status="processing")
    session.add(job)
    session.commit()
    job_id = job.id

    update_job_progress(job_id, "fetching")
    update_job_progress(job_id, "understanding", "共 5 个段落")

    s = session.get(GenerationJob, job_id)
    session.refresh(s)
    progress = s.progress_json
    assert progress["step"] == "understanding"
    assert progress["label"] == "正在理解文章"
    assert progress["pct"] == 35
    assert progress["detail"] == "共 5 个段落"

    keys = [step[0] for step in JOB_STEPS]
    assert keys[0] == "queued"
    assert "done" in keys and "failed" in keys


def test_resolve_template_prefers_category_then_global(session):
    # Use a unique template name so the test is independent of other tests
    session.add(PromptTemplate(name="resolve_section", version=1, content="全局 section 模板", active=True, category=None))
    session.add(PromptTemplate(name="resolve_section", version=2, content="技术分享 section 模板", active=True, category="tech_share"))
    session.commit()

    label, tpl = _resolve_template("resolve_section", "tech_share")
    assert "技术分享" in label
    assert "技术分享 section 模板" in tpl.render(title="", summary="", key_points=[], section_title="", section_goal="", style_context="", user_requirements="")

    label, tpl = _resolve_template("resolve_section", "github_repo")
    assert "全局" in label
    assert "全局 section 模板" in tpl.render(title="", summary="", key_points=[], section_title="", section_goal="", style_context="", user_requirements="")

    _load_template("resolve_section")  # no category -> global, no exception


def test_generator_uses_category_specific_prompt(session):
    source, job = _make_test_data(session)
    session.add(PromptTemplate(name="article", version=1, content="全局 article 模板", active=True, category=None))
    session.add(PromptTemplate(name="article", version=2, content="技术分享 article 模板：{{ title }}", active=True, category="tech_share"))
    session.commit()

    GeneratorService().process_job(job.id)
    session.expire_all()

    job = session.get(GenerationJob, job.id)
    prompts_used = (job.prompts_used_json or {}).get("prompts", {})
    assert "技术分享" in prompts_used.get("article", "")
    assert prompts_used.get("understand", "")
    assert (job.understand_json or {}).get("category") == "tech_share"


def test_outline_prompt_uses_real_source_type_and_category_for_github(session):
    source, job = _make_test_data(session)
    source.source_type = SourceType.github.value
    session.add(source)
    session.commit()

    GeneratorService().process_job(job.id)

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    rendered = (job.prompts_used_json or {}).get("rendered_prompts", {})
    assert "来源类型：github" in rendered.get("understand", "")
    assert "来源类型：github" in rendered.get("outline", "")
    assert "素材分类：tech_share" in rendered.get("outline", "")


def test_outline_prompt_switches_to_repo_review_for_github_repo_category(session):
    source, job = _make_test_data(session)
    source.source_type = SourceType.github.value
    session.add(source)
    session.commit()

    from app.services.llm import MockLLMProvider

    original_understand = MockLLMProvider.complete

    def _understand_as_repo(self, request):
        if request.get("task") == "understand":
            import json as _json

            return _json.dumps({
                "summary": "这是一篇关于该素材的模拟摘要，用于测试和验证生成流程。",
                "key_points": ["第一个关键信息点", "第二个关键信息点", "第三个关键信息点"],
                "angles": [{"name": "技术解读", "reason": "适合开发者读者"}],
                "recommended_angle": "技术解读",
                "category": "github_repo",
            })
        return original_understand(self, request)

    MockLLMProvider.complete = _understand_as_repo
    try:
        GeneratorService().process_job(job.id)
    finally:
        MockLLMProvider.complete = original_understand

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    rendered = (job.prompts_used_json or {}).get("rendered_prompts", {})
    assert "素材分类：github_repo" in rendered.get("outline", "")
    assert "使用教程" in rendered.get("outline", "")


def test_article_prompt_branches_by_category():
    from app.services.generator import _jinja_env

    ctx = dict(
        title="t", summary="s", key_points=["a"], angle="角度", sections=[],
        style_context="", user_requirements="无特殊要求", source_content="c",
        key_data=[], source_url="https://github.com/a/b", source_type="github",
        brand_name="小奏技术",
    )
    repo = _jinja_env.get_template("article.j2").render(**ctx, category="github_repo")
    assert "使用教程" in repo

    news = _jinja_env.get_template("article.j2").render(**ctx, category="hot_news")
    assert "参考链接与引用" in news
    assert "使用教程" not in news

    generic = _jinja_env.get_template("article.j2").render(**ctx, category="")
    assert "参考链接与引用" in generic


def test_normalize_article_strips_fabricated_copyright_and_adds_brand_footer():
    md = """# 草稿

开头内容。

结束。

© 2024 技术博主，版权所有。

作者：资深技术博主
"""
    out = GeneratorService._normalize_article(md)
    assert "© 2024" not in out
    assert "技术博主" not in out
    assert "作者" not in out
    assert settings.WECHAT_ACCOUNT_NAME in out
    assert out.strip().endswith(settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME))


def test_generator_faithful_mode(session):
    source, job = _make_test_data(session)
    job.generation_mode = "faithful"
    session.add(job)
    session.commit()

    GeneratorService().process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert job.status == JobStatus.done.value or job.status == JobStatus.failed.value
    assert job.article_markdown is not None
    assert len(job.sections_json) > 0
    assert all(sec.get("id", "").startswith("faithful-") for sec in job.sections_json)
    assert "# 文章草稿" not in job.article_markdown
    assert settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME) in job.article_markdown


def test_split_faithful_chunks_keeps_paragraph_grouping():
    text = "\n\n".join([f"第{i}段。" * 40 for i in range(20)])
    chunks = GeneratorService._split_faithful_chunks(text)
    assert len(chunks) >= 2
    assert all(len(c) <= 2200 + 100 for c in chunks)


def test_normalize_article_removes_series_framing_line():
    md = """这是「How It Actually Works」系列的第 6 部分——一个拆解后端工程师依赖的系统系列。

正文第一段技术内容。
"""
    out = GeneratorService._normalize_article(md)
    assert "系列" not in out
    assert "正文第一段技术内容" in out


def test_assemble_injects_section_headings_when_missing():
    svc = GeneratorService()
    sections = [
        {"id": "s1", "title": "分区设计", "content": "正文内容，没有自带标题。"},
        {"id": "s2", "title": "消费者组", "content": "## 消费者组\n已自带标题。"},
    ]
    md = svc._assemble_article(sections, with_heading=True)
    assert "## 分区设计" in md
    assert "## 消费者组" in md
    assert md.count("## 消费者组") == 1
    assert "# 文章草稿" not in md


def test_ensure_source_link_appends_github_url_when_missing():
    md = "## 结尾\n\n去 GitHub 看看就完了\n\n本文由「小奏技术」整理转发，仅供技术学习参考。"
    out = GeneratorService._ensure_source_link(md, "https://github.com/JuliusBrussee/caveman")
    assert "https://github.com/JuliusBrussee/caveman" in out
    assert "项目地址" in out
    footer = settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME)
    assert out.rstrip().endswith(footer)


def test_ensure_source_link_keeps_existing_link():
    md = "## 结尾\n\n项目地址：https://github.com/JuliusBrussee/caveman\n\n本文由「小奏技术」整理转发，仅供技术学习参考。"
    out = GeneratorService._ensure_source_link(md, "https://github.com/JuliusBrussee/caveman")
    assert out == md


def test_ensure_source_link_skips_non_github():
    md = "## 结尾\n\n结束。"
    out = GeneratorService._ensure_source_link(md, "https://example.com/post")
    assert out == md
