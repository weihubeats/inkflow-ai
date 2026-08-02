from dataclasses import dataclass, field
from typing import Optional
from bs4 import BeautifulSoup
import markdownify
import re
from app.models import Source, ParsedContent
from app.utils import detect_language, strip_html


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


def _parse_blog(source: Source) -> ParsedResult:
    if not source.raw_html:
        raise ParserError("No raw_html available for blog source")

    soup = BeautifulSoup(source.raw_html, "lxml")

    # Extract title
    title = ""
    title_tag = soup.find("title")
    if title_tag:
        title = title_tag.get_text(strip=True)
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True)
    if not title:
        title = "Untitled"

    # Extract images
    images = []
    for img in soup.find_all("img"):
        src = img.get("src", "")
        if src and src not in images:
            images.append(src)

    # Extract code blocks from raw_html
    code_blocks = []
    for pre in soup.find_all("pre"):
        code = pre.get_text(strip=True)
        if code:
            code_blocks.append(code)

    # Convert HTML to Markdown
    md_text = markdownify.markdownify(source.raw_html, heading_style="ATX")
    md_text = "\n".join(line for line in md_text.split("\n") if line.strip())

    # Plain text
    plain_text = source.raw_text or strip_html(source.raw_html)
    plain_text = "\n".join(line for line in plain_text.split("\n") if line.strip())

    language = detect_language(plain_text)

    return ParsedResult(
        title=title,
        author=None,
        language=language,
        plain_text=plain_text,
        markdown_text=md_text,
        images=images,
        code_blocks=code_blocks,
    )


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

    language = detect_language(content)

    # Extract code blocks from plain text
    code_blocks = re.findall(r"```[^\n]*\n([\s\S]*?)```", content)

    return ParsedResult(
        title=title,
        author=None,
        language=language,
        plain_text=content.strip(),
        markdown_text=content.strip(),
        code_blocks=code_blocks,
        extra=md,
    )


def _parse_twitter(source: Source) -> ParsedResult:
    text = source.raw_text or ""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    title = lines[0][:60] if lines else "Untitled"
    language = detect_language(text)
    return ParsedResult(
        title=title,
        author=None,
        language=language,
        plain_text=text,
        markdown_text=text,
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
