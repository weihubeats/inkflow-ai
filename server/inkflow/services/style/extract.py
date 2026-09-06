"""范文提炼：抓取几篇范文，AI 提炼风格规则，确认后入库。

v1 的「应用」还会把规则追加进 prompt 模板创建新版本；v2 规则本身就会通过
build_style_context 注入每次生成，追加进模板属于重复注入，因此砍掉。
"""
import logging

from sqlmodel import select

from inkflow.core.constants import ARTICLE_CATEGORIES
from inkflow.db import get_session
from inkflow.models import Source, StyleRule
from inkflow.services.llm import get_llm_provider, load_json_from_llm
from inkflow.services.pipeline.fetch import get_fetcher
from inkflow.services.pipeline.parse import parse_source
from inkflow.services.pipeline.urls import normalize_url, url_hash
from inkflow.services.prompts import render as render_prompt

logger = logging.getLogger(__name__)

MAX_ARTICLES = 20
MAX_ARTICLE_CHARS = 5000
RULE_SOURCE = "article_import"


def _normalize_category(raw: str) -> str:
    raw = (raw or "").strip()
    return raw if raw in ARTICLE_CATEGORIES else ""


def analyze_urls(urls: list[str]) -> dict:
    """抓取并分析范文，返回提案；确认前不落库。"""
    if not urls:
        raise ValueError("请输入至少一个文章 URL")
    if len(urls) > MAX_ARTICLES:
        raise ValueError(f"一次最多分析 {MAX_ARTICLES} 个 URL")

    articles: list[dict] = []
    fetch_errors: list[dict] = []
    for url in urls:
        url = normalize_url(url)
        try:
            result = get_fetcher(url).fetch(url)
            if result.fetch_status != "fetched" or not result.raw_text:
                fetch_errors.append({"url": url, "error": result.error_message or "抓取失败"})
                continue
            source = Source(
                url=url,
                url_hash=url_hash(url),
                source_type=result.source_type,
                raw_html=result.raw_html or f"<html><body><pre>{result.raw_text}</pre></body></html>",
                raw_text=result.raw_text,
            )
            parsed = parse_source(source)
            articles.append({"title": parsed.title, "content": parsed.plain_text[:MAX_ARTICLE_CHARS]})
        except Exception as e:
            fetch_errors.append({"url": url, "error": str(e)[:200]})

    if not articles:
        detail = "；".join(e["error"] for e in fetch_errors[:5])
        raise ValueError(f"所有 URL 均抓取失败：{detail}")

    llm = get_llm_provider()
    prompt = render_prompt("style_import", articles=articles)
    response = llm.complete({"task": "style_import", "prompt": prompt, "temperature": 0.4, "expect_json": True})
    data = load_json_from_llm(response)

    rules = [r.strip() for r in data.get("style_rules", []) if r and r.strip()][:15]
    if not rules:
        raise ValueError("未从文章中提炼出风格规则，请重试")

    return {
        "articles": data.get("articles", []),
        "category": _normalize_category(str(data.get("category", ""))),
        "style_rules": rules,
        "fetch_errors": fetch_errors,
    }


def apply_proposal(proposal: dict) -> dict:
    """应用确认后的提案：新增风格规则（可带分类）。"""
    rules = proposal.get("style_rules") or []
    category = proposal.get("category") or None

    if category and category not in ARTICLE_CATEGORIES:
        raise ValueError(f"未知分类：{category}")

    session = get_session()
    try:
        existing = {r.rule.lower() for r in session.exec(select(StyleRule)).all()}
        added_rules: list[str] = []
        for rule in rules:
            rule = (rule or "").strip()
            key = rule.lower()
            if not rule or key in existing:
                continue
            session.add(StyleRule(rule=rule, weight=2.0, source=RULE_SOURCE, category=category))
            existing.add(key)
            added_rules.append(rule)
        session.commit()
    finally:
        session.close()

    return {"added_rules": added_rules, "category": category}
