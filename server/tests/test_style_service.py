from sqlmodel import select

from inkflow.core.constants import ARTICLE_CATEGORIES
from inkflow.models import StyleRule, UserArticle
from inkflow.services.style.corpus import StyleService, _chunk_text, classify_article


def test_classify_article_returns_valid_category():
    category, reason = classify_article("测试标题", "这是一篇测试文章正文。")
    assert category in ARTICLE_CATEGORIES
    assert reason


def test_chunk_text():
    text = "Paragraph one.\n\nParagraph two.\n\nParagraph three."
    chunks = _chunk_text(text, chunk_size=200)
    assert len(chunks) >= 1


def test_style_service_import(session, tmp_path):
    test_dir = tmp_path / "articles"
    test_dir.mkdir()
    (test_dir / "article1.md").write_text("# 测试文章一\n\n这是一篇测试文章的正文内容，用于验证风格库导入功能。")
    (test_dir / "article2.md").write_text("# 测试文章二\n\n第二篇文章的内容，包含一些技术要点。")

    service = StyleService()
    count = service.import_articles_from_directory(str(test_dir))

    assert count == 2

    from sqlmodel import select
    articles = session.exec(select(UserArticle)).all()
    # 库里可能有其它测试导入的语料，只统计本目录的
    mine = [a for a in articles if a.file_path and a.file_path.startswith(str(test_dir))]
    assert len(mine) == 2
    for article in mine:
        assert article.category == "tech_share"


def test_style_service_search(session, tmp_path, tmp_path_factory):
    from inkflow.core.config import settings
    settings.VECTOR_STORE_PATH = tmp_path_factory.getbasetemp() / "test_vector.jsonl"

    test_dir = tmp_path / "articles"
    test_dir.mkdir()
    (test_dir / "test.md").write_text("# Test\n\nThis is a test article with some content about Python programming.")

    service = StyleService()
    service.import_articles_from_directory(str(test_dir))

    results = service.search_style_examples("Python", k=3)
    assert len(results) >= 1
    for r in results:
        assert r["metadata"].get("category") == "tech_share"


def test_search_style_examples_filters_by_category(session, tmp_path, tmp_path_factory):
    from inkflow.core.config import settings
    settings.VECTOR_STORE_PATH = tmp_path_factory.getbasetemp() / "filter_vector.jsonl"

    test_dir = tmp_path / "articles"
    test_dir.mkdir()
    (test_dir / "test.md").write_text("# Test\n\nSome article content.")

    service = StyleService()
    service.import_articles_from_directory(str(test_dir))

    matches = service.search_style_examples("Test", k=3, category="tech_share")
    assert len(matches) >= 1

    none = service.search_style_examples("Test", k=3, category="github_repo")
    assert len(none) == 0


def test_build_style_context_with_category(session):
    session.add(StyleRule(rule="全局规则", weight=1.0, source="test"))
    session.add(StyleRule(rule="技术分享规则", weight=1.0, source="test", category="tech_share"))
    session.add(StyleRule(rule="仓库规则", weight=1.0, source="test", category="github_repo"))
    session.commit()

    from inkflow.services.style.rules import build_style_context

    ctx = build_style_context("查询", category="tech_share")
    assert "【目标文章类型】tech_share" in ctx
    assert "全局规则" in ctx
    assert "技术分享规则" in ctx
    assert "仓库规则" not in ctx

    ctx_global = build_style_context("查询")
    assert "全局规则" in ctx_global
    assert "技术分享规则" not in ctx_global


def test_reclassify_articles(session, tmp_path, tmp_path_factory):
    from inkflow.core.config import settings
    settings.VECTOR_STORE_PATH = tmp_path_factory.getbasetemp() / "reclass_vector.jsonl"

    service = StyleService()
    session.add(UserArticle(title="旧文章", content="正文内容", category=None))
    session.commit()

    result = service.reclassify_articles()

    assert result["classified"] >= 1
    article = session.exec(select(UserArticle).where(UserArticle.title == "旧文章")).first()
    assert article.category == "tech_share"


def test_style_service_style_rules(session):
    from inkflow.models import StyleRule
    from inkflow.services.style.rules import get_enabled_style_rules

    session.add(StyleRule(rule="测试规则", weight=1.0, source="test"))
    session.commit()
    rules = get_enabled_style_rules()
    assert len(rules) > 0
