"""风格语料库：导入本地文章目录、向量化、分类、相似检索。"""
import re
from pathlib import Path

from sqlmodel import select

from inkflow.core.config import settings
from inkflow.db import get_session
from inkflow.models import UserArticle
from inkflow.services.embeddings import get_embedding_provider
from inkflow.services.style.vector_store import LocalVectorStore, VectorItem


def classify_article(title: str, content: str) -> tuple[str, str]:
    """LLM 把文章分到 ARTICLE_CATEGORIES 之一，返回 (category, reason)。"""
    from inkflow.core.constants import ARTICLE_CATEGORIES
    from inkflow.services.llm import get_llm_provider, load_json_from_llm
    from inkflow.services.prompts import render as render_prompt

    llm = get_llm_provider()
    prompt = render_prompt("classify", title=title, content=content[:3000], categories=ARTICLE_CATEGORIES)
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
            raise ValueError(f"目录不存在：{directory}")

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

                        title = file_path.stem
                        first_heading = re.search(r"^#\s+(.+)", content, re.MULTILINE)
                        if first_heading:
                            title = first_heading.group(1).strip()

                        category, _ = classify_article(title, content)

                        existing = session.exec(
                            select(UserArticle).where(UserArticle.file_path == str(file_path))
                        ).first()
                        if existing:
                            existing.content = content
                            existing.category = category or existing.category
                            session.add(existing)
                            article_id = existing.id
                        else:
                            article = UserArticle(title=title, file_path=str(file_path), content=content,
                                                  category=category or None)
                            session.add(article)
                            session.commit()
                            article_id = article.id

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
            items.append(VectorItem(
                id=f"{article_id}_{idx}",
                text=chunk,
                vector=vector,
                metadata=metadata,
            ))
        return items

    def reclassify_articles(self) -> dict:
        """全部语料重新分类并重建向量库。"""
        session = get_session()
        try:
            articles = session.exec(select(UserArticle)).all()
            counts: dict[str, int] = {}
            for article in articles:
                category, _ = classify_article(article.title, article.content)
                article.category = category or None
                session.add(article)
                key = category or "uncategorized"
                counts[key] = counts.get(key, 0) + 1
            session.commit()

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
        return self.store.query(vector, k=k, metadata_filter=metadata_filter)

    def list_articles(self, category: str | None = None) -> list[UserArticle]:
        session = get_session()
        try:
            query = select(UserArticle).order_by(UserArticle.id.desc())
            articles = session.exec(query).all()
        finally:
            session.close()
        if category:
            articles = [a for a in articles if a.category == category]
        return articles
