import logging
from pathlib import Path

from sqlmodel import select

from app.config import BASE_DIR
from app.database import get_session
from app.models import PromptTemplate, Source, StyleRule
from app.services.fetcher import get_fetcher
from app.services.generator import _load_template
from app.services.llm import get_llm_provider, load_json_from_llm
from app.services.parser import parse_source
from app.services.style_service import ARTICLE_CATEGORIES
from app.services.url_service import normalize_url, url_hash

logger = logging.getLogger(__name__)

PROMPT_NAMES = ["section", "outline", "titles", "rewrite"]
MAX_ARTICLES = 20
MAX_ARTICLE_CHARS = 5000
RULE_SOURCE = "article_import"


def _current_prompt_content(name: str, category: str | None = None) -> str | None:
    """Content of the prompt currently in effect for the given category:
    active category-scoped DB template, else active global DB template, else .j2."""
    session = get_session()
    try:
        if category:
            tpl = session.exec(
                select(PromptTemplate).where(
                    PromptTemplate.name == name,
                    PromptTemplate.category == category,
                    PromptTemplate.active == True,
                )
            ).first()
            if tpl and tpl.content.strip():
                return tpl.content
        tpl = session.exec(
            select(PromptTemplate).where(
                PromptTemplate.name == name,
                PromptTemplate.category.is_(None),
                PromptTemplate.active == True,
            )
        ).first()
        if tpl and tpl.content.strip():
            return tpl.content
    finally:
        session.close()
    file_path = BASE_DIR / "app" / "prompts" / f"{name}.j2"
    return file_path.read_text(encoding="utf-8") if file_path.exists() else None


def _build_prompt_updates(rules: list[str], category: str | None = None, names: list[str] | None = None) -> dict[str, str]:
    """Append the imported style rules to the generation prompts in effect
    for the given category."""
    block = "【风格导入补充要求（参考热门公众号文章风格）】\n" + "\n".join(f"- {r}" for r in rules) + "\n"
    updates = {}
    for name in (names or PROMPT_NAMES):
        content = _current_prompt_content(name, category)
        if content:
            updates[name] = content.rstrip() + "\n\n" + block
    return updates


def prompt_updates_for_category(rules: list[str], category: str | None = None) -> dict:
    """Build prompt_updates for a chosen category (used when the user switches
    the target category on the frontend before applying)."""
    rules = [r.strip() for r in rules if r and r.strip()]
    if not rules:
        raise ValueError("请先分析出风格规则，再生成提示词")
    return {"prompt_updates": _build_prompt_updates(rules, category)}


def _normalize_category(raw: str) -> str:
    raw = (raw or "").strip()
    if raw not in ARTICLE_CATEGORIES:
        return ""
    return raw


def analyze_urls(urls: list[str]) -> dict:
    """Fetch and analyze example articles, returning a proposal that is NOT
    applied until the user confirms via apply_proposal()."""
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
    tpl = _load_template("style_import")
    prompt = tpl.render(articles=articles)
    response = llm.complete({"task": "style_import", "prompt": prompt, "temperature": 0.4, "expect_json": True})
    data = load_json_from_llm(response)

    rules = [r.strip() for r in data.get("style_rules", []) if r and r.strip()][:15]
    if not rules:
        raise ValueError("未从文章中提炼出风格规则，请重试")

    category = _normalize_category(str(data.get("category", "")))

    return {
        "articles": data.get("articles", []),
        "category": category,
        "style_rules": rules,
        "prompt_updates": _build_prompt_updates(rules, category),
        "fetch_errors": fetch_errors,
    }


def apply_proposal(proposal: dict) -> dict:
    """Apply a confirmed proposal: add style rules and create new active
    prompt template versions. Rules are tagged with proposal['category'] if set."""
    rules = proposal.get("style_rules") or []
    prompt_updates = proposal.get("prompt_updates") or {}
    category = proposal.get("category") or None

    session = get_session()
    try:
        existing = {r.rule.lower(): r for r in session.exec(select(StyleRule)).all()}
        added_rules: list[str] = []
        for rule in rules:
            rule = rule.strip()
            key = rule.lower()
            if not key or key in existing:
                continue
            session.add(StyleRule(rule=rule, weight=2.0, source=RULE_SOURCE, category=category))
            existing[key] = None
            added_rules.append(rule)

        updated_prompts: list[dict] = []
        for name, content in prompt_updates.items():
            content = content.strip()
            if not content:
                continue
            others = session.exec(
                select(PromptTemplate).where(PromptTemplate.name == name)
            ).all()
            same_cat = [t for t in others if (t.category or None) == category]
            version = max((t.version for t in same_cat), default=0) + 1
            session.add(PromptTemplate(
                name=name, version=version, content=content, active=True, score=1.0, category=category,
            ))
            for other in same_cat:
                other.active = False
                session.add(other)
            updated_prompts.append({"name": name, "version": version, "category": category})

        session.commit()
    finally:
        session.close()

    return {"added_rules": added_rules, "updated_prompts": updated_prompts}
