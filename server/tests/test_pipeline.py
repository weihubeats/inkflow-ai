"""管线测试：mock LLM 下完整跑通 process_job，以及各阶段纯函数。"""
import json
from sqlmodel import select

from inkflow.core.config import settings
from inkflow.models import FetchStatus, GenerationJob, JobStatus, Source, SourceType, TitleCandidate
from inkflow.services.pipeline.generate import GenerationStages, clean_section
from inkflow.services.pipeline.assemble import (
    assemble_sections,
    ensure_source_link,
    normalize_article,
)
from inkflow.services.pipeline.runner import process_job, update_job_progress
from tests.conftest import _unique_hash


def _make_test_data(session):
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


def test_process_job_full_run(session):
    source, job = _make_test_data(session)
    process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert job.status == JobStatus.done.value or job.status == JobStatus.failed.value
    assert job.article_markdown is not None
    assert job.article_html is not None
    assert job.understand_json is not None
    assert len(job.sections_json) > 0
    assert job.understand_json.get("category") == "tech_share"


def test_process_job_generates_titles(session):
    source, job = _make_test_data(session)
    process_job(job.id)

    titles = session.exec(select(TitleCandidate).where(TitleCandidate.job_id == job.id)).all()
    assert len(titles) >= 10


def test_process_job_creative_single_section(session):
    source, job = _make_test_data(session)
    process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert len(job.sections_json) == 1
    assert job.sections_json[0]["id"] == "article-1"
    assert job.sections_json[0]["content"].startswith("##")


def test_process_job_skips_non_queued(session):
    source, job = _make_test_data(session)
    job.status = JobStatus.done.value
    session.add(job)
    session.commit()

    process_job(job.id)
    session.refresh(job)
    assert job.status == JobStatus.done.value


def test_clean_section_removes_repeated_title():
    content = "## 核心脚本：防损坏\n\n正文第一段。\n\n## 核心脚本：防损坏\n\n正文第二段。"
    cleaned = clean_section(content, "核心脚本：防损坏")
    assert "## 核心脚本：防损坏" not in cleaned
    assert cleaned.startswith("正文第一段")
    assert "正文第二段" in cleaned


def test_clean_section_keeps_plain_content():
    content = "## 小标题\n\n这是正常段落内容。"
    cleaned = clean_section(content, "主段落标题")
    assert cleaned.startswith("## 小标题")
    assert "这是正常段落内容" in cleaned


def test_clean_section_removes_bare_title_first_line():
    content = "行动建议：构建完整的灾难恢复体系\n\n正文从这里开始。"
    cleaned = clean_section(content, "行动建议：构建完整的灾难恢复体系")
    assert not cleaned.startswith("行动建议")
    assert cleaned.startswith("正文从这里开始")


def test_update_job_progress_writes_steps(session):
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


def test_job_steps_single_source():
    from inkflow.core.constants import JOB_STEPS

    keys = [step[0] for step in JOB_STEPS]
    assert keys[0] == "queued"
    assert "done" in keys and "failed" in keys


def test_rendered_prompts_record_real_context(session):
    source, job = _make_test_data(session)
    source.source_type = SourceType.github.value
    session.add(source)
    session.commit()

    process_job(job.id)

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    rendered = (job.prompts_used_json or {}).get("rendered_prompts", {})
    assert "来源类型：github" in rendered.get("understand", "")
    assert "来源类型：github" in rendered.get("outline", "")
    assert "素材分类：tech_share" in rendered.get("outline", "")


def test_rendered_prompts_switch_structure_for_repo_category(session):
    source, job = _make_test_data(session)
    source.source_type = SourceType.github.value
    session.add(source)
    session.commit()

    from inkflow.services.llm import MockLLMProvider

    original_understand = MockLLMProvider.complete

    def _understand_as_repo(self, request):
        if request.get("task") == "understand":
            return json.dumps({
                "summary": "这是一篇关于该素材的模拟摘要，用于测试和验证生成流程。",
                "key_points": ["第一个关键信息点", "第二个关键信息点", "第三个关键信息点"],
                "angles": [{"name": "技术解读", "reason": "适合开发者读者"}],
                "recommended_angle": "技术解读",
                "category": "github_repo",
            })
        return original_understand(self, request)

    MockLLMProvider.complete = _understand_as_repo
    try:
        process_job(job.id)
    finally:
        MockLLMProvider.complete = original_understand

    session.expire_all()
    job = session.get(GenerationJob, job.id)
    rendered = (job.prompts_used_json or {}).get("rendered_prompts", {})
    assert "素材分类：github_repo" in rendered.get("outline", "")
    assert "使用教程" in rendered.get("outline", "")


def test_article_prompt_branches_by_category():
    from inkflow.services.prompts import resolve_template

    _, tpl = resolve_template("article")
    ctx = dict(
        title="t", summary="s", key_points=["a"], angle="角度", sections=[],
        style_context="", user_requirements="无特殊要求", source_content="c",
        key_data=[], source_url="https://github.com/a/b", source_type="github",
        brand_name="小奏技术",
    )
    repo = tpl.render(**ctx, category="github_repo")
    assert "使用教程" in repo

    news = tpl.render(**ctx, category="hot_news")
    assert "参考链接与引用" in news
    assert "使用教程" not in news

    generic = tpl.render(**ctx, category="")
    assert "参考链接与引用" in generic


def test_normalize_article_strips_fabricated_copyright_and_adds_brand_footer():
    md = """# 草稿

开头内容。

结束。

© 2024 技术博主，版权所有。

作者：资深技术博主
"""
    out = normalize_article(md)
    assert "© 2024" not in out
    assert "作者" not in out
    assert settings.WECHAT_ACCOUNT_NAME in out
    assert out.strip().endswith(settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME))


def test_normalize_article_removes_series_framing_line():
    md = """这是「How It Actually Works」系列的第 6 部分——一个拆解后端工程师依赖的系统系列。

正文第一段技术内容。
"""
    out = normalize_article(md)
    assert "系列" not in out
    assert "正文第一段技术内容" in out


def test_faithful_mode_full_run(session):
    source, job = _make_test_data(session)
    job.generation_mode = "faithful"
    session.add(job)
    session.commit()

    process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert job.status == JobStatus.done.value
    assert job.article_markdown is not None
    assert len(job.sections_json) > 0
    assert all(sec.get("id", "").startswith("faithful-") for sec in job.sections_json)
    assert "# 文章草稿" not in job.article_markdown
    assert settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME) in job.article_markdown


def test_split_faithful_chunks_keeps_paragraph_grouping():
    text = "\n\n".join([f"第{i}段。" * 40 for i in range(20)])
    chunks = GenerationStages.split_faithful_chunks(text)
    assert len(chunks) >= 2
    assert all(len(c) <= 2200 + 100 for c in chunks)


def test_assemble_injects_section_headings_when_missing():
    sections = [
        {"id": "s1", "title": "分区设计", "content": "正文内容，没有自带标题。"},
        {"id": "s2", "title": "消费者组", "content": "## 消费者组\n已自带标题。"},
    ]
    md = assemble_sections(sections, with_heading=True)
    assert "## 分区设计" in md
    assert "## 消费者组" in md
    assert md.count("## 消费者组") == 1
    assert "# 文章草稿" not in md


def test_ensure_source_link_appends_github_url_when_missing():
    md = "## 结尾\n\n去 GitHub 看看就完了\n\n本文由「小奏技术」整理转发，仅供技术学习参考。"
    out = ensure_source_link(md, "https://github.com/JuliusBrussee/caveman")
    assert "https://github.com/JuliusBrussee/caveman" in out
    assert "项目地址" in out
    footer = settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME)
    assert out.rstrip().endswith(footer)


def test_ensure_source_link_keeps_existing_link():
    md = "## 结尾\n\n项目地址：https://github.com/JuliusBrussee/caveman\n\n本文由「小奏技术」整理转发，仅供技术学习参考。"
    out = ensure_source_link(md, "https://github.com/JuliusBrussee/caveman")
    assert out == md


def test_ensure_source_link_skips_non_github():
    md = "## 结尾\n\n结束。"
    out = ensure_source_link(md, "https://example.com/post")
    assert out == md


def test_prompts_list_contains_all_names():
    from inkflow.services.prompts import PROMPT_NAMES, list_templates

    items = list_templates()
    assert {i["name"] for i in items} == set(PROMPT_NAMES)
    for item in items:
        assert item["files"], f"{item['name']} 缺少默认文件"

def test_process_job_deai_pass_applied(session):
    """创作模式默认跑「去 AI 味」：mock deai 输出带（已去 AI 味）标记。"""
    source, job = _make_test_data(session)
    process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert job.status == JobStatus.done.value
    assert "（已去 AI 味）" in (job.article_markdown or "")
    prompts_used = (job.prompts_used_json or {}).get("prompts", {})
    assert prompts_used.get("deai") == "deai（全局）"


def test_process_job_deai_pass_disabled(session):
    """设置页关闭 DEAI_PASS 时不跑润色。"""
    from inkflow.services.runtime_config import set_runtime_config

    set_runtime_config({"DEAI_PASS": "false"})
    try:
        source, job = _make_test_data(session)
        process_job(job.id)
        job = session.get(GenerationJob, job.id)
        session.refresh(job)
        assert job.status == JobStatus.done.value
        assert "（已去 AI 味）" not in (job.article_markdown or "")
    finally:
        set_runtime_config({"DEAI_PASS": ""})


def test_process_job_faithful_skips_deai(session):
    """忠实译模式不跑去 AI 味（保持忠实性）。"""
    source, job = _make_test_data(session)
    job.generation_mode = "faithful"
    session.add(job)
    session.commit()

    process_job(job.id)

    job = session.get(GenerationJob, job.id)
    session.refresh(job)
    assert job.status == JobStatus.done.value
    assert "（已去 AI 味）" not in (job.article_markdown or "")


def test_deai_stage_rejects_unusable_output():
    """模型输出空/无标题结构时保底用原文。"""
    from inkflow.services.llm import MockLLMProvider

    class BadDeaiProvider(MockLLMProvider):
        def complete(self, request):
            if request.get("task") == "deai":
                return "嗯我觉得写得挺好"
            return super().complete(request)

    stages = GenerationStages(BadDeaiProvider())
    original = "## 开头引入\n\n正文内容"
    assert stages.deai(original) == original


def test_titles_second_chance_without_json_mode():
    """JSON 模式被网关拒绝时，去掉 response_format 重试一次，成功则不记降级。"""
    from inkflow.services.llm import MockLLMProvider

    calls = []

    class FlakyJsonProvider(MockLLMProvider):
        def complete(self, request):
            calls.append(bool(request.get("expect_json")))
            if request.get("task") == "titles" and request.get("expect_json"):
                raise ValueError("gateway rejects response_format")
            return super().complete(request)

    stages = GenerationStages(FlakyJsonProvider())
    titles = stages.titles(summary="s", angle="a", style_context="",
                           user_req="", category="", key_data=[])
    assert len(titles) == 10
    assert calls == [True, False]  # 先 JSON 模式，再普通模式
    assert titles[0]["style"] == "干货型"  # 第二次拿到了真标题，不是占位
    assert stages.recorder.warnings == []


def test_titles_fallback_warns_and_placeholders():
    """模型彻底不可用时用占位标题，并记录降级告警供排查。"""
    from inkflow.services.llm import MockLLMProvider

    class DeadProvider(MockLLMProvider):
        def complete(self, request):
            raise RuntimeError("network down")

    stages = GenerationStages(DeadProvider())
    titles = stages.titles(summary="s", angle="a", style_context="",
                           user_req="", category="", key_data=[])
    assert len(titles) == 10
    assert all(t["text"].startswith("模拟标题") for t in titles)
    assert any("标题生成失败" in w for w in stages.recorder.warnings)


def test_understand_fallback_warns():
    """理解失败兜底时同样记录告警。"""
    from inkflow.services.llm import MockLLMProvider

    class DeadProvider(MockLLMProvider):
        def complete(self, request):
            raise RuntimeError("network down")

    from inkflow.models import ParsedContent
    stages = GenerationStages(DeadProvider())
    parsed = ParsedContent(source_id=0, title="t", plain_text="正文", markdown_text="正文")
    data = stages.understand(parsed, user_req="", source_type="blog")
    assert data["summary"] == "无法理解内容摘要。"
    assert any("素材理解失败" in w for w in stages.recorder.warnings)


def test_article_failure_shows_reason():
    """正文生成失败时占位 + 告警里带失败原因。"""
    from inkflow.services.llm import MockLLMProvider

    class DeadProvider(MockLLMProvider):
        def complete(self, request):
            raise RuntimeError("LLM API error (HTTP 429): rate limited, retry later")

    stages = GenerationStages(DeadProvider())
    content = stages.article(
        title="t", summary="s", key_points=[], angle="a", sections=[],
        style_context="", user_req="", category="", source_content="正文",
        key_data=[], source_url="https://example.com", source_type="blog",
    )
    assert "生成失败" in content
    assert any("正文生成失败" in w and "429" in w for w in stages.recorder.warnings)
