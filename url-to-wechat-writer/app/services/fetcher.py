import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx
import trafilatura
from bs4 import BeautifulSoup

from app.config import settings
from app.services.url_service import normalize_url, parse_github_url


@dataclass
class FetchResult:
    source_type: str
    fetch_status: str
    raw_html: str | None = None
    raw_text: str | None = None
    metadata: dict = field(default_factory=dict)
    error_message: str | None = None


class FetcherError(Exception):
    pass


class BaseFetcher:
    def match(self, url: str) -> bool:
        raise NotImplementedError

    def fetch(self, url: str, source_text_override: str | None = None) -> FetchResult:
        raise NotImplementedError


class BlogFetcher(BaseFetcher):
    def match(self, url: str) -> bool:
        parsed = normalize_url(url)
        from app.services.url_service import detect_source_type
        return detect_source_type(parsed) == "blog"

    def _browser_headers(self) -> dict:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
        }

    @property
    def _fallback_timeout(self) -> int:
        # 降级层用更短超时，避免整条链累计等待过久
        return max(5, settings.REQUEST_TIMEOUT // 2)

    def _fetch_direct(self, url: str) -> str:
        with httpx.Client(timeout=settings.REQUEST_TIMEOUT, follow_redirects=True, headers=self._browser_headers()) as client:
            resp = client.get(url)
            resp.raise_for_status()
            raw_html = resp.text
            if len(raw_html) > settings.MAX_FETCH_BYTES:
                raw_html = raw_html[:settings.MAX_FETCH_BYTES]
            return raw_html

    def _extract_text(self, raw_html: str) -> str:
        text = trafilatura.extract(
            raw_html,
            include_comments=False,
            include_tables=True,
            include_links=False,
            output_format="txt",
            favor_precision=True,
        )
        if text:
            return text
        soup = BeautifulSoup(raw_html, "lxml")
        for tag in soup(["script", "style", "noscript", "nav", "footer"]):
            tag.decompose()
        article = soup.find(["article", "main", "div.post", "div.content"])
        if article:
            text = article.get_text(separator="\n", strip=True)
        else:
            text = soup.get_text(separator="\n", strip=True)
        return "\n".join(line for line in text.split("\n") if line.strip())

    def _fetch_medium_json(self, url: str) -> str | None:
        """Medium 官方的 ?format=json 接口，返回页面全文 JSON，无需登录。"""
        parsed = normalize_url(url)
        host = (urlparse(parsed).hostname or "").lower()
        if host != "medium.com" and not host.endswith(".medium.com"):
            return None
        try:
            with httpx.Client(timeout=self._fallback_timeout, follow_redirects=True, headers=self._browser_headers()) as client:
                resp = client.get(f"{parsed}?format=json")
                resp.raise_for_status()
                raw = resp.text
            match = re.search(r"while\(1\);</x>", raw)
            if match:
                raw = raw[match.end():]
            data = json.loads(raw)
            value = data.get("payload", {}).get("value", {})
            content = value.get("content") or value.get("previewContent") or {}
            paragraphs = content.get("bodyModel", {}).get("paragraphs", [])
            text_parts = [p.get("text") for p in paragraphs if p.get("text")]
            title = value.get("title", "")
            text = f"# {title}\n\n" + "\n\n".join(text_parts) if title else "\n\n".join(text_parts)
            return text.strip() or None
        except Exception:
            return None

    def _fetch_reader(self, url: str) -> str | None:
        """通用 Reader API（默认 r.jina.ai）：把任意 URL 转成干净 Markdown，绕开大部分反爬/登录墙。"""
        try:
            headers = {"Accept": "text/plain"}
            if settings.READER_API_KEY:
                headers["Authorization"] = f"Bearer {settings.READER_API_KEY}"
            reader_url = f"{settings.READER_API_BASE_URL.rstrip('/')}/{normalize_url(url)}"
            with httpx.Client(timeout=self._fallback_timeout, follow_redirects=True, headers=headers) as client:
                resp = client.get(reader_url)
                resp.raise_for_status()
                return resp.text.strip() or None
        except Exception:
            return None

    def _fetch_wayback(self, url: str) -> str | None:
        """Wayback Machine 存档兜底：对付已删除、登录墙或封锁的页面。"""
        try:
            with httpx.Client(timeout=self._fallback_timeout, follow_redirects=True) as client:
                resp = client.get("https://archive.org/wayback/available", params={"url": normalize_url(url)})
                resp.raise_for_status()
                snap = resp.json().get("archived_snapshots", {}).get("closest", {})
            snap_url = snap.get("url") if snap.get("available") else None
            if not snap_url:
                return None
            raw_html = self._fetch_direct(snap_url)
            return self._extract_text(raw_html) or None
        except Exception:
            return None

    def fetch(self, url: str, source_text_override: str | None = None) -> FetchResult:
        if source_text_override:
            return FetchResult(
                source_type="blog",
                fetch_status="fetched",
                raw_text=source_text_override,
                metadata={"fetcher": "blog_manual"},
            )

        normalized = normalize_url(url)
        errors: list[str] = []

        # Layer 1: 直连抓取
        try:
            raw_html = self._fetch_direct(normalized)
            text = self._extract_text(raw_html)
            if text:
                return FetchResult(
                    source_type="blog",
                    fetch_status="fetched",
                    raw_html=raw_html,
                    raw_text=text,
                    metadata={"fetcher": "blog", "fetched_url": normalized, "method": "direct"},
                )
            errors.append("direct: 页面提取不到正文")
        except Exception as e:
            errors.append(f"direct: {e!s}")

        # Layer 2: Medium 官方 JSON 接口（免登录）
        text = self._fetch_medium_json(normalized)
        if text:
            return FetchResult(
                source_type="blog",
                fetch_status="fetched",
                raw_text=text,
                metadata={"fetcher": "blog", "fetched_url": normalized, "method": "medium_json"},
            )
        errors.append("medium_json: 失败")

        # Layer 3: 通用 Reader API
        text = self._fetch_reader(normalized)
        if text:
            return FetchResult(
                source_type="blog",
                fetch_status="fetched",
                raw_text=text,
                metadata={"fetcher": "blog", "fetched_url": normalized, "method": "reader"},
            )
        errors.append("reader: 失败")

        # Layer 4: Wayback Machine 存档
        text = self._fetch_wayback(normalized)
        if text:
            return FetchResult(
                source_type="blog",
                fetch_status="fetched",
                raw_text=text,
                metadata={"fetcher": "blog", "fetched_url": normalized, "method": "wayback"},
            )
        errors.append("wayback: 无可用存档")

        return FetchResult(
            source_type="blog",
            fetch_status="manual_required",
            error_message="自动抓取失败（可能被登录墙或反爬拦截），请手动粘贴正文。"
            + " ".join(errors),
            metadata={"fetcher": "blog_fallback", "fetched_url": normalized},
        )


class GithubFetcher(BaseFetcher):
    def match(self, url: str) -> bool:
        from app.services.url_service import detect_source_type
        return detect_source_type(normalize_url(url)) == "github"

    def _get_headers(self) -> dict:
        headers = {"Accept": "application/vnd.github.v3+json", "User-Agent": "url-to-wechat-writer"}
        if settings.GITHUB_TOKEN:
            headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
        return headers

    def _fetch_api(self, api_url: str) -> dict | None:
        try:
            with httpx.Client(timeout=settings.REQUEST_TIMEOUT) as client:
                resp = client.get(api_url, headers=self._get_headers())
                resp.raise_for_status()
                return resp.json()
        except Exception:
            return None

    def _fetch_raw(self, api_url: str) -> str | None:
        try:
            headers = {**self._get_headers(), "Accept": "application/vnd.github.raw"}
            with httpx.Client(timeout=settings.REQUEST_TIMEOUT) as client:
                resp = client.get(api_url, headers=headers)
                resp.raise_for_status()
                return resp.text
        except Exception:
            return None

    def fetch(self, url: str, source_text_override: str | None = None) -> FetchResult:
        if source_text_override:
            return FetchResult(
                source_type="github",
                fetch_status="fetched",
                raw_text=source_text_override,
                metadata={"fetcher": "github_manual"},
            )

        parsed = parse_github_url(url)
        owner, repo = parsed["owner"], parsed["repo"]
        url_type = parsed["url_type"]
        metadata = {
            "fetcher": "github", "url_type": url_type,
            "owner": owner, "repo": repo, "github_url": url,
        }

        try:
            repo_data = self._fetch_api(f"https://api.github.com/repos/{owner}/{repo}")
            if repo_data:
                metadata["stars"] = repo_data.get("stargazers_count", 0)
                metadata["forks"] = repo_data.get("forks_count", 0)
                metadata["language"] = repo_data.get("language")
                metadata["description"] = repo_data.get("description")
                metadata["topics"] = repo_data.get("topics", [])

            if url_type == "issue" and "issue_number" in parsed:
                issue_data = self._fetch_api(f"https://api.github.com/repos/{owner}/{repo}/issues/{parsed['issue_number']}")
                if issue_data:
                    metadata["issue_title"] = issue_data.get("title", "")
                    metadata["issue_body"] = issue_data.get("body", "") or ""
                    text = f"# {issue_data.get('title', 'Untitled Issue')}\n\n{issue_data.get('body', '')}"
                    return FetchResult(
                        source_type="github", fetch_status="fetched",
                        raw_text=text, metadata=metadata,
                    )

            if url_type == "release" and "release_tag" in parsed:
                release_data = self._fetch_api(f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{parsed['release_tag']}")
                if release_data:
                    metadata["release_name"] = release_data.get("name", "")
                    metadata["release_tag"] = parsed["release_tag"]
                    metadata["release_body"] = release_data.get("body", "") or ""
                    text = f"# {release_data.get('name', release_data.get('tag_name', ''))}\n\n{release_data.get('body', '')}"
                    return FetchResult(
                        source_type="github", fetch_status="fetched",
                        raw_text=text, metadata=metadata,
                    )

            # Default: repo + README
            readme_raw = self._fetch_raw(f"https://api.github.com/repos/{owner}/{repo}/readme")
            name = repo_data.get("full_name", repo) if repo_data else repo
            description = repo_data.get("description", "") if repo_data else ""
            topics = repo_data.get("topics", []) if repo_data else []

            parts = []
            parts.append(f"# {name}")
            if description:
                parts.append(f"\n> {description}\n")
            if topics:
                parts.append(f"\n**Topics:** {', '.join(topics)}\n")
            if readme_raw:
                parts.append(readme_raw)

            text = "\n".join(parts)
            return FetchResult(
                source_type="github", fetch_status="fetched",
                raw_text=text, metadata=metadata,
            )

        except Exception as e:
            return FetchResult(
                source_type="github", fetch_status="failed",
                error_message=f"Failed to fetch GitHub: {e!s}",
                metadata={**metadata, "fetcher": "github"},
            )


class TwitterFetcher(BaseFetcher):
    def match(self, url: str) -> bool:
        from app.services.url_service import detect_source_type
        return detect_source_type(normalize_url(url)) == "twitter"

    def fetch(self, url: str, source_text_override: str | None = None) -> FetchResult:
        if source_text_override:
            return FetchResult(
                source_type="twitter",
                fetch_status="fetched",
                raw_text=source_text_override,
                metadata={"fetcher": "twitter_manual"},
            )
        return FetchResult(
            source_type="twitter",
            fetch_status="manual_required",
            error_message="Twitter/X 链接需要手动粘贴正文或线程内容",
            metadata={"fetcher": "twitter_manual_required"},
        )

def get_fetcher(url: str) -> BaseFetcher:
    from app.services.url_service import detect_source_type
    normalized = normalize_url(url)
    stype = detect_source_type(normalized)
    if stype == "github":
        return GithubFetcher()
    if stype == "twitter":
        return TwitterFetcher()
    return BlogFetcher()
