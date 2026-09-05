"""文章组装：正文规范化、配图插入、来源链接、Markdown → 公众号 HTML。"""
import html
import re

from app.services.runtime_config import get_runtime_config_typed


def footer_text() -> str:
    cfg = get_runtime_config_typed("generate")
    return str(cfg["WECHAT_FOOTER"]).format(account=str(cfg["WECHAT_ACCOUNT_NAME"]))


_COPYRIGHT_LINE_RE = re.compile(r"(?mi)^\s*(?:©|版权(?:所有|声明|归|维护)|作者[\s:：]*|By\s).*$")
_SERIES_FRAMING_RE = re.compile(r"(?mi)^(?:这是|本文是|这篇文章是|此为|此篇是).{0,24}(?:系列的第?|系列(?:之|中)?).{0,60}.*$")


def normalize_article(md: str) -> str:
    """清理模型随手编的版权行/系列框架句，压缩空行，统一追加配置的公众号页脚。"""
    md = _COPYRIGHT_LINE_RE.sub("", md)
    md = _SERIES_FRAMING_RE.sub("", md)
    md = re.sub(r"(?m)^\s*$", "", md)
    md = re.sub(r"\n\n\n+", "\n\n", md).strip()
    return md + "\n\n" + footer_text()


def ensure_source_link(md: str, source_url: str) -> str:
    """GitHub 来源的素材，若正文里没出现来源地址，在结尾补一条项目地址。"""
    if not source_url or "github.com" not in source_url:
        return md
    if source_url in md:
        return md
    footer = footer_text()
    link_line = f"\n\n**项目地址**：[{source_url}]({source_url})"
    if footer in md:
        return md.replace(footer, f"{link_line}\n\n{footer}")
    return md.rstrip() + link_line


def insert_images_after_intro(md: str, images: list[dict]) -> str:
    """把素材配图插到文章开头引入节之后（第二个标题之前）；找不到插文末。"""
    if not images:
        return md
    img_lines = [f"![配图]({im['web_path']})" for im in images]
    lines = md.splitlines()
    heading_count = 0
    for i, ln in enumerate(lines):
        if ln.strip().startswith(("## ", "# ")):
            heading_count += 1
            if heading_count == 2:
                return "\n".join(lines[:i]) + "\n" + "\n".join(img_lines) + "\n" + "\n".join(lines[i:])
    return md.rstrip() + "\n\n" + "\n".join(img_lines)


def assemble_sections(sections: list[dict], with_heading: bool = True,
                      images: list[dict] | None = None) -> str:
    """把分段列表拼成整篇 Markdown（忠实译模式 / 多段重写模式）。"""
    parts: list[str] = []
    for idx, sec in enumerate(sections):
        content = sec.get("content", "")
        title = sec.get("title", "")
        if with_heading and title and not content.lstrip().startswith("#"):
            parts.append(f"## {title}\n")
        parts.append(content)
        # 素材图片贴到开头引入段之后
        if images and idx == 0:
            for im in images:
                parts.append(f"![配图]({im['web_path']})")
        parts.append("")
    return normalize_article("\n".join(parts))


def markdown_to_wechat_html(markdown_text: str) -> str:
    """Markdown → 微信公众号兼容的内联样式 HTML。"""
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
