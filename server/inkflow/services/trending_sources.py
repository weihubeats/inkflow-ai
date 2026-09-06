"""热点来源目录与可插拔抓取器。

目录数据来自 ``inkflow/trending_sources.json``：每个来源 = {key, name, type, params, enabled}。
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

from inkflow.core.config import BASE_DIR
from inkflow.services.runtime_config import get_runtime_config_typed

logger = logging.getLogger(__name__)

SOURCES_PATH = BASE_DIR / "inkflow" / "trending_sources.json"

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
    category: str = ""
    params: dict = field(default_factory=dict)
    enabled: bool = True


# ---------------------------------------------------------------------------
# 来源目录
# ---------------------------------------------------------------------------

def get_categories() -> dict[str, str]:
    """分类 key -> 中文名（来自目录文件的 categories 字段）。"""
    try:
        with open(SOURCES_PATH, encoding="utf-8") as f:
            catalog = json.load(f)
        cats = catalog.get("categories")
        if isinstance(cats, dict):
            return {str(k): str(v) for k, v in cats.items()}
    except (OSError, ValueError):
        pass
    return {}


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
            category=(e.get("category") or "").strip(),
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
# 抓取器：v2ex_hot（V2EX 官方接口，无需 Key）
# ---------------------------------------------------------------------------

def _fetch_v2ex_hot(params: dict) -> list[dict]:
    limit = max(1, min(50, int(params.get("limit") or 25)))
    try:
        with httpx.Client(timeout=20, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            resp = client.get("https://www.v2ex.com/api/topics/hot.json")
            resp.raise_for_status()
            topics = resp.json()
    except Exception as e:
        logger.warning("V2EX 抓取失败: %s", e)
        return []

    if not isinstance(topics, list):
        return []
    items: list[dict] = []
    for t in topics[:limit]:
        title = (t.get("title") or "").strip()
        if not title:
            continue
        content = _strip_html(t.get("content") or "")
        if content and len(content) > 300:
            content = content[:300]
        items.append({
            "title": title,
            "url": t.get("url") or f"https://www.v2ex.com/t/{t.get('id')}",
            "description": content,
            "extra": {
                "replies": t.get("replies"),
                "node": ((t.get("node") or {}).get("title") or None),
                "member": (t.get("member") or {}).get("username"),
            },
        })
    return items


# ---------------------------------------------------------------------------
# 抓取器：x_trends（X/Twitter 热门话题关键词，经 getdaytrends 聚合页解析；
# X 官方趋势接口需要登录态，第三方聚合页单次请求即可）
# ---------------------------------------------------------------------------

_VOLUME_RE = re.compile(r"^[\d,]+$")


def _parse_x_trends_html(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    items: list[dict] = []
    seen: set[str] = set()
    for row in soup.select("tr"):
        a = row.select_one("a")
        if not a:
            continue
        keyword = a.get_text(" ", strip=True)
        if not keyword or keyword.lower() in ("trends", "topic"):
            continue
        if keyword.lower() in seen:
            continue
        volume = None
        for td in row.select("td")[::-1]:
            text = td.get_text(" ", strip=True)
            if text and _VOLUME_RE.match(text):
                volume = _parse_count(text)
                break
        seen.add(keyword.lower())
        items.append({
            "title": keyword,
            "url": "https://x.com/search?q=" + quote(keyword) + "&src=trend_click",
            "description": None,
            "extra": {"volume": volume},
        })
    return items


def _fetch_x_trends(params: dict) -> list[dict]:
    limit = max(1, min(50, int(params.get("limit") or 25)))
    cfg = get_runtime_config_typed("fetch")
    region = (params.get("region") or "").strip().strip("/").lower()
    url = "https://getdaytrends.com/" + (f"{region}/" if region else "")
    html = _http_get_text(url, cfg)
    if not html:
        logger.warning("X 热门话题抓取失败（getdaytrends 不可达）")
        return []
    return _parse_x_trends_html(html)[:limit]


# ---------------------------------------------------------------------------
# 抓取器：reddit_hot
# Reddit 的 JSON 接口对未登录请求返回 403 拦截，改用官方 Atom RSS（登出态可用）。
# 注意：RSS 不带分数/评论数；条目 URL 优先外链文章（可直接抓原文），自帖用站内链接。
# ---------------------------------------------------------------------------

_ATOM_NS = "{http://www.w3.org/2005/Atom}"


def _parse_reddit_feed(xml_text: str) -> list[dict]:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        logger.warning("Reddit RSS 解析失败: %s", e)
        return []

    items: list[dict] = []
    for entry in root.findall(f"{_ATOM_NS}entry"):
        title = (entry.findtext(f"{_ATOM_NS}title") or "").strip()
        link_el = entry.find(f"{_ATOM_NS}link")
        post_url = (link_el.get("href") if link_el is not None else "") or ""
        author = (entry.findtext(f"{_ATOM_NS}author/{_ATOM_NS}name") or "").removeprefix("/u/")
        cat_el = entry.find(f"{_ATOM_NS}category")
        subreddit = (cat_el.get("term") if cat_el is not None else "") or ""

        external = ""
        description = ""
        content_html = entry.findtext(f"{_ATOM_NS}content") or ""
        if content_html:
            soup = BeautifulSoup(content_html, "lxml")
            for a in soup.select("a"):
                if "[link]" in (a.get_text() or ""):
                    external = a.get("href") or ""
                    break
            text = soup.get_text(" ", strip=True)
            # 外链帖的内容只有 "submitted by /u/x [link] [comments]" 标记，无正文
            text = re.sub(r"submitted by.*?\[comments\]", "", text, flags=re.S)
            text = re.sub(r"\[link\]|\[comments\]", " ", text)
            description = text.strip()

        items.append({
            "title": title,
            "url": external or post_url,
            "description": description[:300] or None,
            "extra": {
                "subreddit": subreddit,
                "author": author,
                "reddit_url": post_url,
            },
        })
    return items


def _fetch_reddit_hot(params: dict) -> list[dict]:
    limit = max(1, min(50, int(params.get("limit") or 25)))
    subreddit = (params.get("subreddit") or "").strip().strip("/") or "popular"
    cfg = get_runtime_config_typed("fetch")
    url = f"https://www.reddit.com/r/{quote(subreddit)}/hot/.rss"
    headers = {"User-Agent": _BROWSER_HEADERS["User-Agent"], "Accept": "application/atom+xml"}
    xml_text = _http_get_text(url, cfg, headers=headers)
    if not xml_text:
        logger.warning("Reddit RSS 抓取失败（%s）", url)
        return []
    return _parse_reddit_feed(xml_text)[:limit]


# ---------------------------------------------------------------------------
# 抓取器：wechat_hot（微信公众号热文榜，经 TopHub 聚合页解析；微信无公开接口）
#
# 条目内容类型 kind（URL 启发式，采集时不抓正文）：
#   article = 文章（站外链接等纯文字页）
#   image   = 图文（公众号图文 / 合集，mp 链接默认归此类）
#   video   = 视频（视频号 / 各视频站链接）
# ---------------------------------------------------------------------------

WECHAT_KIND_ARTICLE = "article"
WECHAT_KIND_IMAGE = "image"
WECHAT_KIND_VIDEO = "video"
WECHAT_KINDS = (WECHAT_KIND_ARTICLE, WECHAT_KIND_IMAGE, WECHAT_KIND_VIDEO)
WECHAT_KIND_LABELS = {WECHAT_KIND_ARTICLE: "文章", WECHAT_KIND_IMAGE: "图文", WECHAT_KIND_VIDEO: "视频"}

# 视频号 / 视频站链接特征（大小写不敏感 ، 子串匹配）
_WECHAT_VIDEO_HINTS = (
    "/video", "channels", "v.qq.com", "douyin.com", "bilibili.com", "b23.tv",
    "xigua.com", "kuaishou.com", "haokan.baidu", "weishi.qq", "miaopai.com",
    "acfun.cn", "youtube.com", "youtu.be", "tiktok.com",
)


def classify_wechat_kind(url: str) -> str:
    """按链接启发式判断微信条目类型（不抓正文，零成本）。"""
    lowered = (url or "").lower()
    if any(h in lowered for h in _WECHAT_VIDEO_HINTS):
        return WECHAT_KIND_VIDEO
    if "mp.weixin.qq.com" in lowered:
        # 公众号图文（含合集 appmsgalbum）；视频榜条目同样落到公众号图文页，
        # 由来源级默认 kind（params.kind）覆盖，见 _fetch_wechat_hot
        return WECHAT_KIND_IMAGE
    return WECHAT_KIND_ARTICLE


def _parse_wechat_hot(html_text: str) -> list[dict]:
    soup = BeautifulSoup(html_text, "lxml")
    items: list[dict] = []
    seen: set[str] = set()
    heat_re = re.compile(r"(\d+(?:\.\d+)?\s*[万千])")
    for tr in soup.select("tr"):
        a = tr.select_one("a[href*='mp.weixin.qq.com']")
        if not a:
            continue
        url = a.get("href", "")
        title = a.get_text(" ", strip=True)
        if not url or not title or url in seen:
            continue
        seen.add(url)
        heat_m = heat_re.search(tr.get_text(" ", strip=True))
        rank_text = (tr.select_one("th") or tr.select_one("td")).get_text(strip=True) if tr.select_one("th") else ""
        # 部分榜单（如视频榜）行内附带公众号名称而无阅读数：取标题/排名/详情之外的
        # 中间单元格做作者（阅读数单元格会被上面的 heat 正则排除）
        author = None
        cells = tr.select("td")
        if len(cells) >= 3:
            middle = cells[2].get_text(" ", strip=True)
            if middle and not heat_re.search(middle):
                author = middle[:60]
        kind = classify_wechat_kind(url)
        items.append({
            "title": title[:200],
            "url": url,
            "description": None,
            "extra": {
                "heat": heat_m.group(1) if heat_m else None,
                "rank_text": rank_text,
                "author": author,
                "kind": kind,
            },
        })
    return items


def _fetch_wechat_hot(params: dict) -> list[dict]:
    limit = max(1, min(50, int(params.get("limit") or 25)))
    cfg = get_runtime_config_typed("fetch")
    node = (params.get("node") or "WnBe01o371").strip() or "WnBe01o371"  # TopHub：微信 24h 热文榜
    default_kind = (params.get("kind") or "").strip()  # 榜单级默认类型（如视频榜整体记为 video）
    html_text = _http_get_text(f"https://tophub.today/n/{node}", cfg)
    if not html_text:
        logger.warning("微信热文榜抓取失败（TopHub 不可达）")
        return []
    items = _parse_wechat_hot(html_text)[:limit]
    if default_kind in WECHAT_KINDS:
        for it in items:
            # 榜单语义优先：视频榜条目即使链到公众号图文页，仍记为视频
            if it["extra"].get("kind") == WECHAT_KIND_IMAGE:
                it["extra"]["kind"] = default_kind
    return items


# ---------------------------------------------------------------------------
# 注册表：新来源类型在这里注册
# ---------------------------------------------------------------------------

HANDLERS = {
    "github_trending": _fetch_github_trending,
    "hacker_news": _fetch_hacker_news,
    "v2ex_hot": _fetch_v2ex_hot,
    "x_trends": _fetch_x_trends,
    "reddit_hot": _fetch_reddit_hot,
    "wechat_hot": _fetch_wechat_hot,
}
