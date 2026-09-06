"""时间与文本小工具。"""
import html
import re
from datetime import datetime, timezone
from html.parser import HTMLParser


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


def truncate(text: str | None, max_len: int) -> str:
    text = text or ""
    if len(text) <= max_len:
        return text
    return text[:max_len] + "..."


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


def escape_html(text: str) -> str:
    return html.escape(text)


def detect_language(text: str) -> str:
    chinese_count = len(re.findall(r"[\u4e00-\u9fff]", text))
    total = len(text)
    if total > 0 and chinese_count / total > 0.1:
        return "zh"
    return "en"
