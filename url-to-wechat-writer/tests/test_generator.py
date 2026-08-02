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


def test_generator_retrieve_section(session):
    source, job = _make_test_data(session)
    GeneratorService().process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert len(job.sections_json) >= 4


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
    session.add(PromptTemplate(name="section", version=1, content="全局 section 模板", active=True, category=None))
    session.add(PromptTemplate(name="section", version=2, content="技术分享 section 模板：{{ section_title }}", active=True, category="tech_share"))
    session.commit()

    GeneratorService().process_job(job.id)
    session.expire_all()

    job = session.get(GenerationJob, job.id)
    prompts_used = (job.prompts_used_json or {}).get("prompts", {})
    assert "技术分享" in prompts_used.get("section", "")
    assert prompts_used.get("understand", "")
    assert (job.understand_json or {}).get("category") == "tech_share"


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
