"""热点来源目录与可插拔抓取器。

目录数据来自 ``app/trending_sources.json``：每个来源 = {key, name, type, params, enabled}。
新增一类来源 = 在下面 HANDLERS 里注册一个抓取函数 + 在 JSON 里加一条配置；
同一 type 可以用不同 params 派生出任意多个来源实例（如按语言/周期的 GitHub 榜）。

抓取函数返回统一形状的条目列表::

    {"title": str, "url": str, "description": str | None, "extra": dict}
"""
import json
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from app.core.config import BASE_DIR
from app.services.runtime_config import get_runtime_config_typed

logger = logging.getLogger(__name__)

SOURCES_PATH = BASE_DIR / "app" / "trending_sources.json"

_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_REPO_HREF = re.compile(r"^/([^/]+)/([^/?#]+)")


@dataclass
class SourceDef:
    key: str
    name: str
    type: str
    params: dict = field(default_factory=dict)
    enabled: bool = True


# ---------------------------------------------------------------------------
# 来源目录
# ---------------------------------------------------------------------------

def get_sources() -> list[SourceDef]:
    """读取来源目录；文件缺失或损坏时回退到内置 GitHub 榜，页面不报错。"""
    try:
        with open(SOURCES_PATH, encoding="utf-8") as f:
            catalog = json.load(f)
        entries = catalog.get("sources")
        if not isinstance(entries, list):
            raise ValueError("sources 必须是数组")
    except (OSError, ValueError) as e:
        logger.warning("trending_sources.json 不可用（%s），使用内置 GitHub 榜", e)
        entries = [{"key": "github", "name": "GitHub Trending", "type": "github_trending"}]

    sources: list[SourceDef] = []
    seen: set[str] = set()
    for e in entries:
        key = (e.get("key") or "").strip()
        stype = (e.get("type") or "").strip()
        if not key or stype not in HANDLERS or key in seen:
            continue
        seen.add(key)
        sources.append(SourceDef(
            key=key,
            name=(e.get("name") or key).strip(),
            type=stype,
            params=e.get("params") or {},
            enabled=bool(e.get("enabled", True)),
        ))
    if not sources:
        sources = [SourceDef(key="github", name="GitHub Trending", type="github_trending")]
    return sources


def find_source(key: str) -> SourceDef | None:
    for s in get_sources():
        if s.key == key:
            return s
    return None


def fetch_source(source: SourceDef) -> list[dict]:
    """按目录定义抓取一个来源，返回统一形状的条目列表。"""
    handler = HANDLERS[source.type]
    return handler(source.params or {})


# ---------------------------------------------------------------------------
# 抓取器：github_trending
# ---------------------------------------------------------------------------

def _parse_count(raw: str | None) -> int | None:
    if not raw:
        return None
    raw = raw.strip().replace(",", "")
    mult = 1
    if raw.endswith(("k", "K")):
        mult = 1000
        raw = raw[:-1]
    try:
        return int(float(raw) * mult)
    except ValueError:
        return None


def _num_from_link(article, suffix: str) -> int | None:
    for a in article.select("a[href]"):
        if a.get("href", "").endswith(suffix):
            span = a.select_one("span")
            if span:
                return _parse_count(span.get_text(strip=True))
    return None


def _parse_trending_html(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    repos: list[dict] = []
    for article in soup.select("article.Box-row"):
        a = article.select_one("h2 a")
        if not a:
            continue
        m = _REPO_HREF.match(a.get("href", "") or "")
        if not m:
            continue
        owner, repo = m.group(1), m.group(2)
        desc_el = article.select_one("p.col-9") or article.select_one("p.col-8") or article.select_one("p")
        description = desc_el.get_text(" ", strip=True) if desc_el else ""
        lang_el = article.select_one("span[itemprop='programmingLanguage']")
        language = lang_el.get_text(strip=True) if lang_el else None
        row_text = article.get_text(" ", strip=True)
        today_m = re.search(r"([\d,.]+[kK]?)\s*stars (?:today|this week|this month)", row_text)
        repos.append({
            "title": f"{owner}/{repo}",
            "url": f"https://github.com/{owner}/{repo}",
            "description": description or None,
            "extra": {
                "owner": owner,
                "repo": repo,
                "language": language,
                "stars": _num_from_link(article, "/stargazers"),
                "stars_today": _parse_count(today_m.group(1)) if today_m else None,
                "forks": _num_from_link(article, "/forks"),
            },
        })
    return repos


def _parse_trending_markdown(md: str) -> list[dict]:
    """Reader API（r.jina.ai）返回的 Markdown 版热榜的兜底解析。"""
    repos: list[dict] = []
    for m in re.finditer(r"\[([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\]\(https?://github\.com/[^)]*\)", md):
        full = m.group(1)
        owner, repo = full.split("/", 1)
        next_line = ""
        for line in md[m.end():].splitlines():
            line = line.strip()
            if line:
                next_line = line
                break
        repos.append({
            "title": full,
            "url": f"https://github.com/{owner}/{repo}",
            "description": None if next_line.startswith("[") else (next_line or None),
            "extra": {"owner": owner, "repo": repo},
        })
    seen: set[str] = set()
    out: list[dict] = []
    for r in repos:
        if r["url"] not in seen:
            seen.add(r["url"])
            out.append(r)
    return out


def _http_get_text(url: str, cfg: dict, headers: dict | None = None, timeout: int | None = None) -> str | None:
    try:
        with httpx.Client(timeout=timeout or cfg["REQUEST_TIMEOUT"], follow_redirects=True,
                          headers=headers or _BROWSER_HEADERS) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.text
    except Exception:
        return None


def _fetch_github_trending(params: dict) -> list[dict]:
    """GitHub Trending。params: language（如 python/rust/go，可空）、since（daily/weekly/monthly）。"""
    cfg = get_runtime_config_typed("fetch")
    language = (params.get("language") or "").strip().lower()
    since = (params.get("since") or "daily").strip().lower()
    if since not in ("daily", "weekly", "monthly"):
        since = "daily"
    url = "https://github.com/trending" + (f"/{quote(language)}" if language else "") + f"?since={since}"

    html = _http_get_text(url, cfg)
    if html:
        repos = _parse_trending_html(html)
        if repos:
            return repos

    # 兜底：Reader API（GitHub 反爬时走这里）
    headers = {"Accept": "text/plain"}
    if cfg["READER_API_KEY"]:
        headers["Authorization"] = f"Bearer {cfg['READER_API_KEY']}"
    reader_url = f"{str(cfg['READER_API_BASE_URL']).rstrip('/')}/{url}"
    md = _http_get_text(reader_url, cfg, headers=headers, timeout=max(15, int(cfg["REQUEST_TIMEOUT"]) // 2))
    if md:
        return _parse_trending_markdown(md.strip())
    return []


# ---------------------------------------------------------------------------
# 抓取器：hacker_news（Algolia 官方接口，单次请求拿全首页）
# ---------------------------------------------------------------------------

def _strip_html(text_html: str | None) -> str | None:
    if not text_html:
        return None
    return BeautifulSoup(text_html, "lxml").get_text(" ", strip=True) or None


def _fetch_hacker_news(params: dict) -> list[dict]:
    limit = max(1, min(50, int(params.get("limit") or 25)))
    try:
        with httpx.Client(timeout=20, follow_redirects=True) as client:
            resp = client.get("https://hn.algolia.com/api/v1/search?tags=front_page")
            resp.raise_for_status()
            hits = resp.json().get("hits", [])
    except Exception as e:
        logger.warning("Hacker News 抓取失败: %s", e)
        return []

    items: list[dict] = []
    for hit in hits[:limit]:
        object_id = hit.get("objectID", "")
        url = hit.get("url") or f"https://news.ycombinator.com/item?id={object_id}"
        items.append({
            "title": (hit.get("title") or "").strip(),
            "url": url,
            "description": _strip_html(hit.get("story_text")),
            "extra": {
                "points": hit.get("points"),
                "comments": hit.get("num_comments"),
                "author": hit.get("author"),
                "hn_item_url": f"https://news.ycombinator.com/item?id={object_id}" if hit.get("url") else None,
            },
        })
    return [i for i in items if i["title"]]


# ---------------------------------------------------------------------------
# 注册表：新来源类型在这里注册
# ---------------------------------------------------------------------------

HANDLERS = {
    "github_trending": _fetch_github_trending,
    "hacker_news": _fetch_hacker_news,
}
