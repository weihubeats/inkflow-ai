import re
from pathlib import Path

from sqlmodel import select

from app.config import settings
from app.database import get_session
from app.models import StyleRule, UserArticle
from app.services.embedding import get_embedding_provider
from app.services.vector_store import LocalVectorStore, VectorItem

ARTICLE_CATEGORIES = {
    "github_repo": "GitHub 仓库推荐：推荐开源项目、工具、库，突出功能亮点与使用价值",
    "tech_share": "技术分享：讲解技术知识、语言特性、框架原理",
    "practical_tips": "实战排坑：踩坑记录、调试实战、操作教程",
    "security": "安全预警：漏洞披露、安全风险、供应链攻击",
    "hot_news": "热点资讯：行业动态、工具评测、观点评论、职场话题",
}

CATEGORY_LABELS = {
    "": "全局（所有类型）",
    "github_repo": "GitHub 仓库推荐",
    "tech_share": "技术分享",
    "practical_tips": "实战排坑",
    "security": "安全预警",
    "hot_news": "热点资讯",
}

SOURCE_TYPE_LABELS = {
    "": "全局（所有来源）",
    "github": "GitHub 链接",
    "blog": "博客文章",
    "twitter": "Twitter/X",
}


def category_label(category: str | None) -> str:
    return CATEGORY_LABELS.get(category or "", category or "全局")


def source_type_label(source_type: str | None) -> str:
    return SOURCE_TYPE_LABELS.get(source_type or "", source_type or "全局")


# 会逼模型编造素材里没有的数据/权威来源/互动套话的风格规则片段。
# 这些规则和"忠于素材"直接冲突，构建风格上下文时默认过滤掉（可用 STYLE_RULE_FABRICATION_FILTER 关闭过滤）。
_FABRICATION_RULE_FRAGMENTS = (
    "必须包含具体数据",
    "出现具体数据",
    "必须引入",
    "引入第三方权威",
    "第三方权威",
    "三段式",
    "对比值",
    "倍数差",
    "必须设问",
    "设问句",
    "互动问题",
    "互动提问",
    "版权信息",
    "强烈冲突",
    "数据呈现",
    "现象→数据",
    "数据对比必须",
)


def classify_article(title: str, content: str) -> tuple[str, str]:
    """Classify an article into one of ARTICLE_CATEGORIES. Returns (category, reason);
    an empty category means classification failed."""
    from app.services.generator import _load_template
    from app.services.llm import get_llm_provider, load_json_from_llm

    llm = get_llm_provider()
    tpl = _load_template("classify")
    prompt = tpl.render(title=title, content=content[:3000], categories=ARTICLE_CATEGORIES)
    response = llm.complete({"task": "classify", "prompt": prompt, "temperature": 0.2, "expect_json": True})
    try:
        data = load_json_from_llm(response)
    except Exception:
        return "", ""
    category = data.get("category", "")
    if category not in ARTICLE_CATEGORIES:
        return "", ""
    return category, data.get("reason", "")


def _chunk_text(text: str, chunk_size: int = 500, min_chunk: int = 200) -> list[str]:
    chunks: list[str] = []
    paragraphs = re.split(r"\n\s*\n", text)
    current = ""
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if len(current) + len(para) > chunk_size and len(current) > min_chunk:
            chunks.append(current.strip())
            current = para
        else:
            current = (current + "\n" + para).strip()
    if current.strip():
        chunks.append(current.strip())
    return chunks


class StyleService:
    def __init__(self):
        self._store: LocalVectorStore | None = None

    @property
    def store(self) -> LocalVectorStore:
        if self._store is None:
            provider = get_embedding_provider()
            self._store = LocalVectorStore(
                path=settings.VECTOR_STORE_PATH,
                dimension=provider.dimension,
            )
        return self._store

    def import_articles_from_directory(self, directory: str) -> int:
        dir_path = Path(directory)
        if not dir_path.exists() or not dir_path.is_dir():
            raise ValueError(f"Directory not found: {directory}")

        session = get_session()
        count = 0
        try:

            for ext in (".md", ".txt", ".html"):
                for file_path in dir_path.rglob(f"*{ext}"):
                    if file_path.name.startswith("."):
                        continue
                    try:
                        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                            content = f.read()

                        # Extract title
                        title = file_path.stem
                        first_heading = re.search(r"^#\s+(.+)", content, re.MULTILINE)
                        if first_heading:
                            title = first_heading.group(1).strip()

                        category, _ = classify_article(title, content)

                        # Create or update UserArticle
                        existing = session.exec(
                            select(UserArticle).where(UserArticle.file_path == str(file_path))
                        ).first()
                        if existing:
                            existing.content = content
                            existing.category = category or existing.category
                        else:
                            article = UserArticle(title=title, file_path=str(file_path), content=content, category=category or None)
                            session.add(article)

                        session.commit()

                        if existing:
                            article_id = existing.id
                        else:
                            article_id = article.id

                        # Chunk and embed
                        items = self._embed_article(article_id, title, category, content)
                        if items:
                            self.store.add(items)
                            count += 1
                    except Exception:
                        continue

        finally:
            session.close()

        return count

    def _embed_article(self, article_id: int, title: str, category: str, content: str) -> list[VectorItem]:
        chunks = _chunk_text(content)
        provider = get_embedding_provider()
        items = []
        for idx, chunk in enumerate(chunks):
            vector = provider.embed(chunk)
            metadata = {"article_id": article_id, "title": title, "chunk_index": idx, "type": "user_article"}
            if category:
                metadata["category"] = category
            item = VectorItem(
                id=f"{article_id}_{idx}",
                text=chunk,
                vector=vector,
                metadata=metadata,
            )
            items.append(item)
        return items

    def reclassify_articles(self) -> dict:
        """Re-classify every stored article and rebuild the vector store so the
        category metadata is up to date."""
        session = get_session()
        articles = session.exec(select(UserArticle)).all()
        counts: dict[str, int] = {}
        for article in articles:
            category, _ = classify_article(article.title, article.content)
            article.category = category or None
            session.add(article)
            key = category or "uncategorized"
            counts[key] = counts.get(key, 0) + 1
        session.commit()
        session.close()

        session = get_session()
        try:
            items = []
            for article in session.exec(select(UserArticle)).all():
                items.extend(self._embed_article(article.id, article.title, article.category or "", article.content))
            if items:
                self.store.delete_by_metadata("type", "user_article")
                self.store.add(items)
        finally:
            session.close()

        return {"classified": sum(counts.values()), "counts": counts}

    def search_style_examples(self, query: str, k: int = 5, category: str | None = None) -> list[dict]:
        provider = get_embedding_provider()
        vector = provider.embed(query)
        metadata_filter = {"type": "user_article"}
        if category:
            metadata_filter["category"] = category
        results = self.store.query(vector, k=k, metadata_filter=metadata_filter)
        return results

    def get_enabled_style_rules(self, category: str | None = None) -> list[StyleRule]:
        session = get_session()
        try:
            rules = session.exec(select(StyleRule).where(StyleRule.enabled == True).order_by(StyleRule.weight.desc())).all()
        finally:
            session.close()
        if category:
            rules = [r for r in rules if not r.category or r.category == category]
        else:
            rules = [r for r in rules if not r.category]
        if settings.STYLE_RULE_FABRICATION_FILTER:
            rules = [r for r in rules if not any(frag in r.rule for frag in _FABRICATION_RULE_FRAGMENTS)]
        return rules

    def build_style_context(self, query: str, category: str | None = None) -> str:
        rules = self.get_enabled_style_rules(category)
        examples = self.search_style_examples(query, k=5, category=category)

        parts = []
        if category and category in ARTICLE_CATEGORIES:
            parts.append(f"【目标文章类型】{category}：{ARTICLE_CATEGORIES[category]}")
            parts.append("")

        if rules:
            parts.append("【用户写作规则】")
            for i, rule in enumerate(rules, 1):
                parts.append(f"{i}. {rule.rule}")
            parts.append("")

        if examples:
            parts.append("【可参考历史文章片段】")
            for i, ex in enumerate(examples, 1):
                parts.append(f"片段 {i}：")
                parts.append(ex["text"][:300])
                parts.append("")

        return "\n".join(parts) if parts else ""
