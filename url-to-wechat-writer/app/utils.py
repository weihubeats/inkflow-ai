import re
import html
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Optional


def utcnow() -> datetime:
    """Naive UTC now (SQLite stores naive datetimes)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_utc(dt: datetime | None) -> datetime | None:
    """Treat naive datetimes as UTC; returns aware UTC datetime."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_local(dt: datetime | None) -> datetime | None:
    """Convert (possibly naive UTC) datetime to the local timezone."""
    if dt is None:
        return None
    return to_utc(dt).astimezone()


def format_local(dt: datetime | None, fmt: str = "%m-%d %H:%M") -> str:
    dt = to_local(dt)
    return dt.strftime(fmt) if dt else ""


def to_iso(dt: datetime | None) -> str:
    """ISO-8601 string with UTC offset, parseable by JS Date()."""
    dt = to_utc(dt)
    return dt.isoformat() if dt else ""


class TagStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self._text_parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self._text_parts.append(data)

    def get_text(self) -> str:
        return "".join(self._text_parts)


def strip_html(html_text: str) -> str:
    p = TagStripper()
    p.feed(html_text)
    return p.get_text()


def markdown_to_wechat_html(markdown_text: str) -> str:
    """Convert Markdown to 微信公众号-compatible HTML with inline styles."""
    lines = markdown_text.split("\n")
    html_parts: list[str] = []
    in_code = False
    in_quote = False
    code_buf: list[str] = []
    quote_buf: list[str] = []

    def close_code() -> None:
        if code_buf:
            txt = html.escape("\n".join(code_buf))
            html_parts.append(
                f'<pre style="background:#f6f8fa;padding:12px;border-radius:6px;'
                f'margin:12px 0;font-size:13px;overflow-x:auto;border:1px solid #e1e4e8;">{txt}</pre>'
            )
            code_buf.clear()

    def close_quote() -> None:
        if quote_buf:
            txt = "".join(quote_buf)
            html_parts.append(
                f'<blockquote style="border-left:3px solid #6366f1;padding:4px 12px;'
                f'margin:12px 0;color:#64748b;">{txt}</blockquote>'
            )
            quote_buf.clear()

    def inline_md(text: str) -> str:
        text = html.escape(text)
        text = re.sub(r"`([^`]+)`", r'<code style="background:#f1f5f9;padding:1px 4px;border-radius:3px;">\1</code>', text)
        text = re.sub(
            r"!\[([^\]]*)\]\(([^)\s]+)\)",
            r'<img src="\2" alt="\1" style="max-width:100%;margin:12px 0;border-radius:6px;"/>',
            text,
        )
        text = re.sub(r"\*\*(.+?)\*\*", r'<strong>\1</strong>', text)
        text = re.sub(r"\*(.+?)\*", r'<em>\1</em>', text)
        text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2" style="color:#6366f1;">\1</a>', text)
        return text

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            close_quote()
            if not in_code:
                in_code = True
                close_code()
            else:
                in_code = False
                close_code()
            continue
        if in_code:
            code_buf.append(stripped)
            continue

        if stripped.startswith("> "):
            close_code()
            txt = inline_md(stripped[2:])
            quote_buf.append(f"<p>{txt}</p>")
            continue
        elif stripped == "":
            close_quote()
            close_code()
            continue

        close_quote()

        if stripped.startswith("# "):
            html_parts.append(f"<h1 style='font-size:20px;margin:24px 0 12px;'>{inline_md(stripped[2:])}</h1>")
        elif stripped.startswith("## "):
            html_parts.append(f"<h2 style='font-size:17px;margin:20px 0 10px;font-weight:600;'>{inline_md(stripped[3:])}</h2>")
        elif stripped.startswith("### "):
            html_parts.append(f"<h3 style='font-size:15px;margin:16px 0 8px;font-weight:600;'>{inline_md(stripped[4:])}</h3>")
        elif stripped.startswith("!"):
            html_parts.append(f"<div style='text-align:center;'>{inline_md(stripped)}</div>")
        elif stripped.startswith("- "):
            html_parts.append(f"<p style='margin:6px 0;'>• {inline_md(stripped[2:])}</p>")
        elif re.match(r"^\d+\. ", stripped):
            html_parts.append(f"<p style='margin:6px 0;'>{inline_md(stripped)}</p>")
        else:
            html_parts.append(f"<p style='margin:8px 0;line-height:1.8;'>{inline_md(stripped)}</p>")

    close_code()
    close_quote()
    return "\n".join(html_parts)


def truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[:max_len] + "..."


def is_chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def detect_language(text: str) -> str:
    chinese_count = len(re.findall(r"[\u4e00-\u9fff]", text))
    total = len(text)
    if total > 0 and chinese_count / total > 0.1:
        return "zh"
    return "en"
