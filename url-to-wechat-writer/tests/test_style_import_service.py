import pytest
from sqlmodel import select

from app.models import PromptTemplate, StyleRule
from app.services import style_import_service as sis
from app.services.fetcher import FetchResult

PROMPT_NAMES = ["section", "outline", "titles", "rewrite"]


class _FakeFetcher:
    def fetch(self, url, source_text_override=None):
        return FetchResult(
            source_type="blog",
            fetch_status="fetched",
            raw_text=f"# 测试文章\n\n这是文章的正文内容，来自 {url}。\n\n第二段。",
        )


def test_analyze_urls_builds_proposal(monkeypatch):
    monkeypatch.setattr(sis, "get_fetcher", lambda url: _FakeFetcher())

    result = sis.analyze_urls(["https://mp.weixin.qq.com/s/abc"])

    assert result["style_rules"]
    assert len(result["articles"]) == 1
    assert result["category"] == "tech_share"
    assert set(result["prompt_updates"].keys()) == set(PROMPT_NAMES)
    for content in result["prompt_updates"].values():
        assert "风格导入补充要求" in content
        assert result["style_rules"][0] in content


def test_prompt_updates_prefers_category_template(session):
    rules = ["规则甲：句尾省略句号"]
    session.add(PromptTemplate(name="imp_cat_section", version=1, content="全局 section 基础", active=True, category=None))
    session.add(PromptTemplate(name="imp_cat_section", version=1, content="技术分享 section 基础", active=True, category="tech_share"))
    session.commit()

    updates = sis._build_prompt_updates(rules, "tech_share", names=["imp_cat_section"])
    assert "技术分享 section 基础" in updates["imp_cat_section"]
    assert "全局 section 基础" not in updates["imp_cat_section"]

    updates_global = sis._build_prompt_updates(rules, None, names=["imp_cat_section"])
    assert "全局 section 基础" in updates_global["imp_cat_section"]


def test_prompt_updates_for_category_requires_rules():
    with pytest.raises(ValueError):
        sis.prompt_updates_for_category(["  "])

    result = sis.prompt_updates_for_category(["规则甲"], "tech_share")
    assert set(result["prompt_updates"].keys()) == set(PROMPT_NAMES)
    assert "规则甲" in result["prompt_updates"]["section"]


def test_analyze_urls_rejects_empty():
    with pytest.raises(ValueError):
        sis.analyze_urls([])


def test_apply_proposal_adds_rules_and_prompts(session):
    rules = ["规则甲：句尾省略句号", "规则乙：多用口语词"]
    # Unique prompt names so the test is independent of other tests
    names = {f"imp_{name}": name for name in PROMPT_NAMES}
    result = sis.apply_proposal({
        "style_rules": rules,
        "prompt_updates": {name: f"{name} 优化后的内容" for name in names},
    })

    assert result["added_rules"] == rules
    stored = session.exec(select(StyleRule)).all()
    stored_texts = [r.rule for r in stored]
    for rule in rules:
        assert rule in stored_texts

    for name in names:
        versions = session.exec(
            select(PromptTemplate).where(PromptTemplate.name == name).order_by(PromptTemplate.version)
        ).all()
        assert versions, f"no versions for {name}"
        assert versions[-1].active is True
        assert versions[-1].content == f"{name} 优化后的内容"
        for older in versions[:-1]:
            assert older.active is False


def test_apply_proposal_deduplicates_rules(session):
    sis.apply_proposal({"style_rules": ["去重测试规则"], "prompt_updates": {}})
    result = sis.apply_proposal({"style_rules": ["去重测试规则", "新规则"], "prompt_updates": {}})

    assert result["added_rules"] == ["新规则"]
