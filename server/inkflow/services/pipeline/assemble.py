"""文章组装：正文规范化、配图插入、来源链接、Markdown → 公众号 HTML。"""
import html
import re

from inkflow.services.runtime_config import get_runtime_config_typed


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



_TABLE_SEP_RE = re.compile(r"^\|?(\s*:?-{1,}:?\s*\|)+\s*:?-{1,}:?\s*\|?$")


def _link_visible_address(href: str) -> str:
    """链接需要补展示的可见地址：GitHub 显示完整仓库路径，其余显示域名。

    公众号（未认证账号）会把 <a> 剥成纯文字，锚点文字若不含地址，
    读者就再也找不到链接目标了。"""
    m = re.match(r"https?://([^/#?]+)((?:/[^?#]*)?)", href or "")
    if not m:
        return ""
    host, path = m.group(1).lower(), (m.group(2) or "").rstrip("/")
    if "github.com" in host and path:
        return f"{host}{path}"
    return host


def _hex_rgba(hex_color: str, alpha: float) -> str:
    h = (hex_color or "#6366f1").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return f"rgba(99,102,241,{alpha})"
    return f"rgba({r},{g},{b},{alpha})"


def _split_table_row(line: str) -> list[str]:
    cell_line = line.strip().strip("|")
    return [c.strip() for c in cell_line.split("|")]


def _is_table_start(stripped: str, next_stripped: str) -> bool:
    """表头行（含 |）+ 下一行是 |---|---| 分隔行。"""
    return "|" in stripped and bool(_TABLE_SEP_RE.match(next_stripped or ""))


def _table_aligns(sep_line: str) -> list[str]:
    aligns = []
    for cell in _split_table_row(sep_line):
        left, right = cell.startswith(":"), cell.endswith(":")
        if left and right:
            aligns.append("center")
        elif right:
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def _theme() -> dict:
    """公众号排版品牌主题（颜色来自运行时配置「排版主题色」）。"""
    cfg = get_runtime_config_typed("generate")
    c = str(cfg.get("WECHAT_THEME_COLOR") or "#6366f1")
    return {
        "color": c,
        "strong": f'<strong style="color:{c};">',
        "code_inline": f'background:#eef2ff;padding:1px 5px;border-radius:3px;color:{c};',
        "link": f"color:{c};",
        "quote_bg": "#f6f7fd",
        "code_bg": "#282c34",
        "code_fg": "#dcdfe4",
    }


def markdown_to_wechat_html(markdown_text: str) -> str:
    """Markdown → 微信公众号兼容 HTML（品牌主题内联样式）。

    覆盖标题/加粗/强调/行内代码/代码块/引用/有序无序列表/图片/分隔线/链接，
    输出不含任何残留 Markdown 语法（--- 会转成排版分隔线），粘贴进公众号
    编辑器即带完整排版，也不会触发「检测到 Markdown 语法」提示。
    """
    t = _theme()
    color = t["color"]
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
                f'<pre style="background:{t["code_bg"]};color:{t["code_fg"]};padding:14px;border-radius:8px;'
                f'margin:14px 0;font-size:13px;line-height:1.6;overflow-x:auto;">{txt}</pre>'
            )
            code_buf.clear()

    def close_quote() -> None:
        if quote_buf:
            txt = "".join(quote_buf)
            html_parts.append(
                f'<blockquote style="border-left:3px solid {color};background:{t["quote_bg"]};'
                f'padding:10px 14px;margin:14px 0;color:#555;">{txt}</blockquote>'
            )
            quote_buf.clear()

    def inline_md(text: str) -> str:
        text = html.escape(text)
        text = re.sub(
            r"`([^`]+)`",
            rf'<code style="{t["code_inline"]}">\1</code>',
            text,
        )
        text = re.sub(
            r"!\[([^\]]*)\]\(([^)\s]+)\)",
            r'<img src="\2" alt="\1" style="max-width:100%;border-radius:8px;margin:8px 0;"/>',
            text,
        )
        text = re.sub(r"\*\*(.+?)\*\*", rf'<strong style="color:{color};">\1</strong>', text)
        text = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", text)
        text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", rf'<a href="\2" style="{t["link"]}">\1</a>', text)

        def _augment_link(m: re.Match) -> str:
            href, link_text = m.group(1), m.group(2)
            visible = _link_visible_address(href)
            if not visible or visible in html.unescape(link_text):
                return m.group(0)
            return (
                f'<a href="{href}" style="{t["link"]}">{link_text}</a>'
                f'<span style="color:#999;font-size:12px;">（{visible}）</span>'
            )

        # 链接锚点文字不含地址时，补一个可见地址（公众号可能剥掉 <a>）
        text = re.sub(r'<a href="([^"]+)"[^>]*>(.*?)</a>', _augment_link, text)
        return text

    hr_html = (
        f'<p style="text-align:center;margin:20px 0;color:{color};">'
        f'<span style="display:inline-block;width:36px;border-top:2px solid {color};margin:0 6px;"></span>'
        f"·"
        f'<span style="display:inline-block;width:36px;border-top:2px solid {color};margin:0 6px;"></span></p>'
    )

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            close_quote()
            if not in_code:
                in_code = True
                close_code()
            else:
                in_code = False
                close_code()
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        # 分隔线：--- / *** / ___（转成品牌分隔符，不留字面 Markdown）
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            close_quote()
            html_parts.append(hr_html)
            i += 1
            continue

        if stripped.startswith("> "):
            close_code()
            txt = inline_md(stripped[2:])
            quote_buf.append(f"<p style='margin:4px 0;line-height:1.75;'>{txt}</p>")
            i += 1
            continue
        elif stripped == "":
            close_quote()
            close_code()
            i += 1
            continue

        close_quote()

        # 表格：表头 + |---| 分隔行 + 连续数据行，渲染成公众号兼容表格
        if i + 1 < len(lines) and _is_table_start(stripped, lines[i + 1].strip()):
            header_cells = _split_table_row(stripped)
            aligns = _table_aligns(lines[i + 1])
            body_rows: list[list[str]] = []
            j = i + 2
            while j < len(lines):
                row_stripped = lines[j].strip()
                if not row_stripped or "|" not in row_stripped or row_stripped.startswith(("```", "> ")):
                    break
                body_rows.append(_split_table_row(row_stripped))
                j += 1

            def _align(k: int) -> str:
                return aligns[k] if k < len(aligns) else "left"

            ths = "".join(
                f'<th style="border:1px solid #e0e3ee;background:{_hex_rgba(color, 0.1)};'
                f'padding:8px 10px;text-align:{_align(k)};color:{color};font-weight:600;">{inline_md(c)}</th>'
                for k, c in enumerate(header_cells)
            )
            body_html = ""
            for r_idx, row in enumerate(body_rows):
                zebra = f"background:{_hex_rgba(color, 0.04)};" if r_idx % 2 == 1 else ""
                body_html += "<tr>" + "".join(
                    f'<td style="border:1px solid #e0e3ee;padding:7px 10px;text-align:{_align(k)};{zebra}">{inline_md(c)}</td>'
                    for k, c in enumerate(row)
                ) + "</tr>"
            html_parts.append(
                '<table style="border-collapse:collapse;width:100%;margin:14px 0;font-size:13px;">'
                f"<thead><tr>{ths}</tr></thead><tbody>{body_html}</tbody></table>"
            )
            i = j
            continue

        if stripped.startswith("# "):
            html_parts.append(f"<h1 style='font-size:20px;margin:28px 0 14px;color:#1f2937;'>{inline_md(stripped[2:])}</h1>")
        elif stripped.startswith("## "):
            html_parts.append(
                f"<h2 style='font-size:18px;margin:26px 0 14px;font-weight:700;color:#1f2937;"
                f"border-left:4px solid {color};padding-left:10px;'>{inline_md(stripped[3:])}</h2>"
            )
        elif stripped.startswith("### "):
            html_parts.append(
                f"<h3 style='font-size:15px;margin:20px 0 10px;font-weight:700;color:{color};'>{inline_md(stripped[4:])}</h3>"
            )
        elif stripped.startswith("!"):
            html_parts.append(f"<div style='text-align:center;'>{inline_md(stripped)}</div>")
        elif stripped.startswith("- "):
            html_parts.append(
                f"<p style='margin:6px 0;line-height:1.75;'><span style='color:{color};font-weight:bold;'>•</span> {inline_md(stripped[2:])}</p>"
            )
        elif (m := re.match(r"^(\d+)\. (.*)$", stripped)):
            html_parts.append(
                f"<p style='margin:6px 0;line-height:1.75;'><span style='color:{color};font-weight:bold;'>{m.group(1)}.</span> {inline_md(m.group(2))}</p>"
            )
        else:
            html_parts.append(f"<p style='margin:0 0 16px;line-height:1.75;font-size:15px;color:#333;'>{inline_md(stripped)}</p>")

        i += 1

    close_code()
    close_quote()
    return "\n".join(html_parts)
