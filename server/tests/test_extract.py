"""范文提炼（extract）：分析提案 + 确认应用（仅规则，v2 起 prompt 由文件管理）。"""
import pytest

from inkflow.services.pipeline.fetch import FetchResult
from inkflow.services.style import extract as extract_service
from inkflow.services.style.rules import list_rules


class _FakeFetcher:
    def fetch(self, url, source_text_override=None):
        return FetchResult(
            source_type="blog",
            fetch_status="fetched",
            raw_text=f"# 测试文章\n\n这是文章的正文内容，来自 {url}。\n\n第二段。",
        )


def test_analyze_urls_builds_proposal(monkeypatch):
    monkeypatch.setattr(extract_service, "get_fetcher", lambda url: _FakeFetcher())

    result = extract_service.analyze_urls(["https://mp.weixin.qq.com/s/abc"])

    assert result["style_rules"]
    assert len(result["articles"]) == 1
    assert result["category"] == "tech_share"
    assert result["fetch_errors"] == []


def test_analyze_urls_rejects_empty():
    with pytest.raises(ValueError):
        extract_service.analyze_urls([])


def test_analyze_urls_rejects_too_many(monkeypatch):
    monkeypatch.setattr(extract_service, "get_fetcher", lambda url: _FakeFetcher())
    with pytest.raises(ValueError):
        extract_service.analyze_urls([f"https://example.com/{i}" for i in range(extract_service.MAX_ARTICLES + 1)])


def test_apply_proposal_adds_rules(session):
    rules = ["提炼应用规则甲：句尾省略句号", "提炼应用规则乙：多用口语词"]
    result = extract_service.apply_proposal({"style_rules": rules, "category": "hot_news"})

    assert result["added_rules"] == rules
    assert result["category"] == "hot_news"
    stored = {r.rule: r for r in list_rules()}
    for rule in rules:
        assert rule in stored
        assert stored[rule].source == "article_import"
        assert stored[rule].category == "hot_news"


def test_apply_proposal_deduplicates_rules(session):
    extract_service.apply_proposal({"style_rules": ["去重测试规则"], "category": None})
    result = extract_service.apply_proposal({"style_rules": ["去重测试规则", "新规则"], "category": None})

    assert result["added_rules"] == ["新规则"]


def test_apply_proposal_rejects_unknown_category():
    with pytest.raises(ValueError):
        extract_service.apply_proposal({"style_rules": ["r"], "category": "unknown_cat"})


def test_fabrication_rules_filtered_from_enabled(session):
    from inkflow.services.style.rules import add_rule, get_enabled_style_rules

    add_rule("开头必须包含具体数据，增强说服力", source="test")
    add_rule("段落保持短小，适合移动端阅读", source="test")

    enabled_texts = [r.rule for r in get_enabled_style_rules()]
    assert "段落保持短小，适合移动端阅读" in enabled_texts
    assert not any("必须包含具体数据" in t for t in enabled_texts)
