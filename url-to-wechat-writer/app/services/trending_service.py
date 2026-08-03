import logging
import re
import threading
from datetime import datetime

import httpx
from bs4 import BeautifulSoup
from sqlmodel import select

from app.config import settings
from app.database import get_session
from app.models import TrendingRepo
from app.services.llm import get_llm_provider, load_json_from_llm
from app.utils import utcnow

logger = logging.getLogger(__name__)

# In-memory collection state (mirrors the style of the job queue module).
# Keys: active / date / stage ("fetching"|"summarizing"|"done") / method / error / updated_at
_state: dict = {
    "active": False,
    "date": "",
    "stage": "",
    "method": "",
    "error": None,
    "updated_at": None,
}

_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_REPO_HREF = re.compile(r"^/([^/]+)/([^/?#]+)")
_COUNT = re.compile(r"([\d,.]+[kK]?)")


def trending_date() -> str:
    """Local date of the trending list (GitHub trending is per-day)."""
    return datetime.now().strftime("%Y-%m-%d")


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
        today_m = re.search(r"([\d,.]+[kK]?)\s*stars today", row_text)
        repos.append({
            "owner": owner,
            "repo": repo,
            "url": f"https://github.com/{owner}/{repo}",
            "description": description,
            "language": language,
            "stars": _num_from_link(article, "/stargazers"),
            "stars_today": _parse_count(today_m.group(1)) if today_m else None,
            "forks": _num_from_link(article, "/forks"),
        })
    return repos


def _parse_trending_markdown(md: str) -> list[dict]:
    """Fallback parser for the r.jina.ai markdown rendering of the trending page."""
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
            "owner": owner,
            "repo": repo,
            "url": f"https://github.com/{owner}/{repo}",
            "description": "" if next_line.startswith("[") else next_line,
            "language": None,
            "stars": None,
            "stars_today": None,
            "forks": None,
        })
    seen: set[str] = set()
    out: list[dict] = []
    for r in repos:
        if r["url"] not in seen:
            seen.add(r["url"])
            out.append(r)
    return out


def _fetch_direct(url: str) -> str | None:
    try:
        with httpx.Client(timeout=settings.REQUEST_TIMEOUT, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.text
    except Exception:
        return None


def _fetch_reader(url: str) -> str | None:
    """通用 Reader API（默认 r.jina.ai）兜底：GitHub 反爬时走这里。"""
    try:
        headers = {"Accept": "text/plain"}
        if settings.READER_API_KEY:
            headers["Authorization"] = f"Bearer {settings.READER_API_KEY}"
        reader_url = f"{settings.READER_API_BASE_URL.rstrip('/')}/{url}"
        with httpx.Client(timeout=max(15, settings.REQUEST_TIMEOUT // 2), follow_redirects=True, headers=headers) as client:
            resp = client.get(reader_url)
            resp.raise_for_status()
            return resp.text.strip() or None
    except Exception:
        return None


def fetch_trending() -> list[dict]:
    """抓取 GitHub Trending 今日列表（直连 HTML → Reader API Markdown 兜底）。"""
    url = "https://github.com/trending"
    html = _fetch_direct(url)
    if html:
        repos = _parse_trending_html(html)
        if repos:
            _state["method"] = "direct"
            return repos[: settings.TRENDING_DAILY_LIMIT]
    md = _fetch_reader(url)
    if md:
        repos = _parse_trending_markdown(md)
        if repos:
            _state["method"] = "reader"
            return repos[: settings.TRENDING_DAILY_LIMIT]
    return []


def _fetch_readme_text(owner: str, repo: str) -> str | None:
    """Best-effort 抓 README 前 2000 字，作为没有官方描述时的 AI 说明素材。"""
    headers = {"Accept": "application/vnd.github.raw", "User-Agent": "url-to-wechat-writer"}
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    try:
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            resp = client.get(f"https://api.github.com/repos/{owner}/{repo}/readme", headers=headers)
            resp.raise_for_status()
            return resp.text[:2000]
    except Exception:
        return None


def summarize_repos(rows: list[TrendingRepo]) -> dict[str, str]:
    """一次 LLM 调用，为所有仓库生成中文说明，返回 {owner/repo: summary}。"""
    if not rows:
        return {}
    lines: list[str] = []
    for r in rows:
        desc = (r.github_description or "").strip()
        if not desc:
            readme = _fetch_readme_text(r.owner, r.repo)
            desc = readme or "（无官方描述和 README）"
        lines.append(f"- {r.owner}/{r.repo}：{desc[:500]}")
    prompt = (
        "以下是今天 GitHub 上的热门仓库列表。请为每个仓库写一段 1-3 句的中文说明，"
        "讲清楚这个仓库是干什么的、解决什么问题、有什么亮点或适用场景，风格像技术博主向读者推荐。\n\n"
        + "\n".join(lines)
        + '\n\n请输出严格的 JSON，不要输出其他任何文字：\n'
        + '{"repos": [{"full_name": "owner/repo", "summary": "中文说明"}]}\n'
        + "每个仓库都必须有对应条目，full_name 必须与上面列表完全一致。"
    )
    llm = get_llm_provider()
    raw = llm.complete({
        "task": "repo_summary",
        "prompt": prompt,
        "temperature": 0.3,
        "max_tokens": 8000,
        "expect_json": True,
    })
    data = load_json_from_llm(raw)
    result: dict[str, str] = {}
    for item in data.get("repos") or []:
        full_name = (item.get("full_name") or "").strip()
        summary = (item.get("summary") or "").strip()
        if full_name and summary:
            result[full_name] = summary
    return result


def collect_trending() -> str:
    """后台线程开始收集今日热门仓库；已在收集时直接返回当前日期。"""
    if _state["active"]:
        return _state["date"]
    date = trending_date()
    _state.update(active=True, date=date, stage="fetching", method="", error=None, updated_at=utcnow())
    thread = threading.Thread(target=_run_collect, args=(date,), daemon=True)
    thread.start()
    return date


def _run_collect(date: str) -> None:
    try:
        _state["stage"] = "fetching"
        repos = fetch_trending()
        if not repos:
            _state["error"] = "未获取到热门仓库（GitHub 直连和 Reader API 都失败），请稍后重试"
            return

        session = get_session()
        try:
            existing = {r.url for r in session.exec(select(TrendingRepo).where(TrendingRepo.date == date)).all()}
            for i, r in enumerate(repos, start=1):
                if r["url"] in existing:
                    continue
                session.add(TrendingRepo(
                    date=date,
                    rank=i,
                    owner=r["owner"],
                    repo=r["repo"],
                    url=r["url"],
                    language=r.get("language"),
                    stars=r.get("stars"),
                    stars_today=r.get("stars_today"),
                    forks=r.get("forks"),
                    github_description=r.get("description"),
                ))
            session.commit()
        finally:
            session.close()

        _state["stage"] = "summarizing"
        session = get_session()
        try:
            rows = session.exec(
                select(TrendingRepo).where(TrendingRepo.date == date).order_by(TrendingRepo.rank)
            ).all()
            summaries = summarize_repos(rows)
            for r in rows:
                if not r.ai_summary:
                    r.ai_summary = summaries.get(f"{r.owner}/{r.repo}")
                session.add(r)
            session.commit()
        finally:
            session.close()

        _state["stage"] = "done"
        logger.info("Trending collect done for %s: %d repos", date, len(repos))
    except Exception as e:
        logger.exception("Trending collect failed for %s", date)
        _state["error"] = str(e)
    finally:
        _state["active"] = False
        _state["updated_at"] = utcnow()
