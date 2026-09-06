"""素材解析：HTML/Markdown → 结构化正文（标题、纯文本、图片、代码块）。"""
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urljoin

import markdownify
from bs4 import BeautifulSoup

from inkflow.core.utils import detect_language, strip_html
from inkflow.models import ParsedContent, Source
from inkflow.services.pipeline.images import extract_image_urls, is_junk_github_image, is_junk_github_image_by_alt

# github.com/<owner>/<repo>/blob/<branch>/<path> → raw 直链（分支从 URL 里直接取）
_GITHUB_BLOB_RE = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$")


@dataclass
class ParsedResult:
    title: str
    author: Optional[str]
    language: str
    plain_text: str
    markdown_text: str
    images: list[str] = field(default_factory=list)
    code_blocks: list[str] = field(default_factory=list)
    key_points: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


class ParserError(Exception):
    pass


def _parse_blog_from_text(source: Source) -> ParsedResult:
    """Reader / Medium JSON 等只返回纯文本/Markdown 来源的降级解析。"""
    text = (source.raw_text or "").strip()
    title = ""
    for ln in text.split("\n"):
        line = ln.strip()
        if line.startswith("# "):
            title = line[2:].strip()
            break
    if not title:
        title = text.split("\n", 1)[0][:60] or "Untitled"

    code_blocks = re.findall(r"```[^\n]*\n([\s\S]*?)```", text)
    plain_text = "\n".join(line for line in text.split("\n") if line.strip())

    return ParsedResult(
        title=title, author=None, language=detect_language(plain_text),
        plain_text=plain_text, markdown_text=text,
        images=extract_source_images(source), code_blocks=code_blocks,
    )


def _parse_blog(source: Source) -> ParsedResult:
    if not source.raw_html and not source.raw_text:
        raise ParserError("No raw_html or raw_text available for blog source")
    if not source.raw_html and source.raw_text:
        return _parse_blog_from_text(source)

    soup = BeautifulSoup(source.raw_html, "lxml")

    title = ""
    title_tag = soup.find("title")
    if title_tag:
        title = title_tag.get_text(strip=True)
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True)
    title = title or "Untitled"

    code_blocks = []
    for pre in soup.find_all("pre"):
        code = pre.get_text(strip=True)
        if code:
            code_blocks.append(code)

    md_text = markdownify.markdownify(source.raw_html, heading_style="ATX")
    md_text = "\n".join(line for line in md_text.split("\n") if line.strip())

    plain_text = source.raw_text or strip_html(source.raw_html)
    plain_text = "\n".join(line for line in plain_text.split("\n") if line.strip())

    return ParsedResult(
        title=title, author=None, language=detect_language(plain_text),
        plain_text=plain_text, markdown_text=md_text,
        images=extract_source_images(source), code_blocks=code_blocks,
    )


def extract_source_images(source: Source) -> list[str]:
    """从原始 HTML 或原始正文提取图片绝对 URL（两者都取，去重）。

    GitHub 来源只保留有内容价值的图片（架构图/原理图/截图），丢弃徽章、
    图标、头像、logo 等装饰性图片。"""
    base_url = source.url or ""
    if source.source_type == "github":
        urls = _extract_github_images(source)
    else:
        urls = []
        if source.raw_html:
            urls += extract_image_urls(source.raw_html, base_url)
        if source.raw_text:
            urls += extract_image_urls(source.raw_text, base_url)

    seen: set[str] = set()
    result = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            result.append(u)
    return result


def _extract_github_images(source: Source) -> list[str]:
    """GitHub README 多为 Markdown，取 ![](url) 及 alt 文本；装饰图按域名/路径/alt 过滤。

    README 里的相对路径按 ``github.com/<owner>/<repo>`` 解析是 404 的，
    必须转成 ``raw.githubusercontent.com`` 才能下载。"""
    md = source.metadata_json or {}
    owner, repo = md.get("owner", ""), md.get("repo", "")
    branch = md.get("default_branch") or "main"
    base_url = source.url or ""
    result: list[str] = []

    def _accept(full: str, alt: str) -> bool:
        if full.lower().startswith(("data:", "blob:")):
            return False
        if is_junk_github_image(full):
            return False
        if is_junk_github_image_by_alt(alt):
            return False
        return True

    def _resolve(src: str) -> str:
        raw = (src or "").strip().split("?")[0]
        blob_m = _GITHUB_BLOB_RE.match(raw)
        if blob_m:
            return (f"https://raw.githubusercontent.com/{blob_m.group(1)}/"
                    f"{blob_m.group(2)}/{blob_m.group(3)}/{blob_m.group(4)}")
        if raw.lower().startswith(("http://", "https://")):
            return raw
        if owner and repo and raw and not raw.startswith("#"):
            return (f"https://raw.githubusercontent.com/{owner}/{repo}/"
                    f"{branch}/{raw.lstrip('/')}")
        return urljoin(base_url, raw)

    if source.raw_html:
        for src in re.findall(r'<img[^>]+(?:src|data-src)\s*=\s*["\']([^"\']+)["\']', source.raw_html, re.IGNORECASE):
            full = _resolve(src)
            if full.startswith(("http://", "https://")) and _accept(full, ""):
                result.append(full)
    if source.raw_text:
        for m in re.finditer(r"!\[\s*([^\]]*)\s*\]\(\s*([^)\s]+)\s*\)", source.raw_text):
            alt, src = m.group(1), m.group(2)
            full = _resolve(src)
            if full.startswith(("http://", "https://")) and _accept(full, alt):
                result.append(full)
    return result


def _parse_github(source: Source) -> ParsedResult:
    md = source.metadata_json or {}
    url_type = md.get("github_url_type", "repo")
    plain_text = source.raw_text or ""

    if url_type == "issue":
        title = md.get("issue_title", "Untitled Issue")
        content = md.get("issue_body", "") or ""
    elif url_type == "release":
        title = md.get("release_name", md.get("release_tag", "Untitled Release"))
        content = md.get("release_body", "") or ""
    else:
        title = md.get("owner", "") + "/" + md.get("repo", "unknown")
        content = plain_text

    code_blocks = re.findall(r"```[^\n]*\n([\s\S]*?)```", content)

    return ParsedResult(
        title=title, author=None, language=detect_language(content),
        plain_text=content.strip(), markdown_text=content.strip(),
        images=extract_source_images(source), code_blocks=code_blocks, extra=md,
    )


def _parse_twitter(source: Source) -> ParsedResult:
    text = source.raw_text or ""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    title = lines[0][:60] if lines else "Untitled"
    return ParsedResult(
        title=title, author=None, language=detect_language(text),
        plain_text=text, markdown_text=text,
    )


def parse_source(source: Source) -> ParsedResult:
    if source.source_type == "github":
        return _parse_github(source)
    if source.source_type == "twitter":
        return _parse_twitter(source)
    return _parse_blog(source)


def parsed_to_model(result: ParsedResult, source_id: int) -> ParsedContent:
    return ParsedContent(
        source_id=source_id,
        title=result.title,
        author=result.author,
        language=result.language,
        plain_text=result.plain_text,
        markdown_text=result.markdown_text,
        images_json=result.images,
        code_blocks_json=result.code_blocks,
        key_points_json=result.key_points,
        extra_json=result.extra,
    )
