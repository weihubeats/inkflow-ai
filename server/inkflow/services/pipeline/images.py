"""配图：提取、装饰图过滤、下载到本地任务目录。"""
import logging
import re
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import httpx

from inkflow.services.runtime_config import get_runtime_config_typed

logger = logging.getLogger(__name__)

# 图片下载时允许的扩展名（svg 按真实格式保存，供网页与 Markdown 展示）
_ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}

_MARKDOWN_IMG_RE = re.compile(r"!\[\s*([^\]]*)\s*\]\(\s*([^)\s]+)\s*\)")
_HTML_IMG_RE = re.compile(r"<img[^>]+(?:src|data-src)\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE | re.DOTALL)

# GitHub README 里常见但无内容价值的装饰性图片域名/路径（徽章、图标、头像、预览图等）
_JUNK_GITHUB_HOSTS = {
    "img.shields.io",
    "shields.io",
    "badgen.net",
    "flat.badgen.net",
    "avatars.githubusercontent.com",
    "opengraph.githubassets.com",
    "github.githubassets.com",
    "contrib.rocks",
    "api.star-history.com",
    "ghchart.rshah.org",
    "api.dicebear.com",
    "placehold.co",
    "picsum.photos",
}
_JUNK_GITHUB_PATH_TOKENS = (
    "/logo", "/icon", "/badge", "/avatar", "/favicon", "/icons/", "/octicon",
    "logo.", "icon.", "badge.", "avatar", "favicon", "octicon", "emoji",
)
# alt 文本里出现这些词也视为装饰性图片（徽章/图标/logo 类）
_JUNK_GITHUB_ALT_WORDS = ("logo", "icon", "badge", "avatar", "徽章", "图标")


def is_junk_github_image(url: str) -> bool:
    """判断 GitHub 来源的图片是否为需要丢弃的装饰性图片（徽章/图标/头像/logo/预览图等）。
    只保留有内容价值的图片（架构图、原理图、截图等）。"""
    if not url:
        return True
    try:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        path = unquote(parsed.path).lower()
    except Exception:
        return True
    for junk_host in _JUNK_GITHUB_HOSTS:
        if host == junk_host or host.endswith("." + junk_host):
            return True
    return any(tok in path for tok in _JUNK_GITHUB_PATH_TOKENS)


def is_junk_github_image_by_alt(alt: str) -> bool:
    alt = (alt or "").strip().lower()
    return any(word in alt for word in _JUNK_GITHUB_ALT_WORDS)


def extract_image_urls(html_or_md: str, base_url: str = "") -> list[str]:
    """从 HTML 或 Markdown 文本中提取图片 URL，解析成绝对地址，去重、去掉 Data URI。"""
    cands: list[str] = []
    for src in _HTML_IMG_RE.findall(html_or_md or ""):
        src = (src or "").strip().split("?")[0]
        if src and src not in cands:
            cands.append(src)
    for _, src in _MARKDOWN_IMG_RE.findall(html_or_md or ""):
        src = (src or "").strip()
        if src and src not in cands:
            cands.append(src)

    resolved: set[str] = set()
    results: list[str] = []
    for src in cands:
        if src.startswith("data:") or src.startswith("blob:"):
            continue
        full = urljoin(base_url or "", src)
        if full.lower().startswith(("http://", "https://")) and full not in resolved:
            resolved.add(full)
            results.append(full)
    return results


def _guess_ext(url: str, content_type: str) -> str:
    """按 URL 路径或响应 Content-Type 推断真实扩展名，避免把 SVG 存成 PNG 之类损坏配图。"""
    path = urlparse(url).path
    ext = Path(unquote(path)).suffix.lower()
    if ext in _ALLOWED_EXT:
        return ext
    ct = (content_type or "").split(";")[0].strip().lower()
    mapping = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/bmp": ".bmp",
        "image/svg+xml": ".svg",
        "image/x-icon": ".ico",
        "image/tiff": ".tiff",
        "image/avif": ".avif",
    }
    ext = mapping.get(ct)
    return ext if ext in _ALLOWED_EXT else ".png"


# 下载时的浏览器身份（部分站点如 mmbiz.qpic.cn 会拦默认 UA/空 Referer 盗链）
_BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# raw.githubusercontent.com 默认分支猜错时换另一个重试
_RAW_BRANCH_RE = re.compile(r"^(https://raw\.githubusercontent\.com/[^/]+/[^/]+/)(main|master)(/.*)$")


def _alt_branch_url(url: str) -> str | None:
    m = _RAW_BRANCH_RE.match(url)
    if not m:
        return None
    other = "master" if m.group(2) == "main" else "main"
    return f"{m.group(1)}{other}{m.group(3)}"


def _download_one(url: str, dest_dir: Path, filename: str, max_bytes: int) -> Path | None:
    """下载单张图片到 dest_dir，返回本地路径；失败或超限返回 None。"""
    try:
        headers = {"User-Agent": _BROWSER_UA, "Referer": f"{urlparse(url).scheme}://{urlparse(url).netloc}/"}
        with httpx.Client(timeout=15, follow_redirects=True, headers=headers) as client:
            try:
                resp = client.get(url)
                resp.raise_for_status()
            except Exception:
                alt = _alt_branch_url(url)
                if not alt:
                    raise
                resp = client.get(alt)
                resp.raise_for_status()
                url = alt
            content = resp.content
        content_type = resp.headers.get("content-type", "")
        if len(content) < 32 or len(content) > max_bytes:
            logger.debug("Image size out of range: %s %dB", url, len(content))
            return None
        ext = _guess_ext(url, content_type)
        if ext not in _ALLOWED_EXT:
            logger.debug("Skipping non-raster image %s (%s)", url, content_type)
            return None
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = dest_dir / f"{filename}{ext}"
        path.write_bytes(content)
        return path
    except Exception as e:
        logger.debug("Failed to download image %s: %s", url, e)
        return None


def download_images(urls: list[str], dest_dir: Path) -> list[dict]:
    """批量下载图片到 dest_dir 目录。

    返回 [{url, file_path, web_path}]，web_path 形如 ``/images/<job_dir>/img_xxx.png``。
    数量与单张大小上限来自运行时配置（生成组）。"""
    cfg = get_runtime_config_typed("generate")
    max_images = int(cfg["MAX_IMAGES_PER_ARTICLE"])
    max_bytes = int(cfg["MAX_IMAGE_BYTES"])

    results: list[dict] = []
    seen_urls: set[str] = set()
    dest_dir.mkdir(parents=True, exist_ok=True)
    for i, url in enumerate(urls, start=1):
        if len(results) >= max_images:
            break
        if url in seen_urls:
            continue
        seen_urls.add(url)
        path = _download_one(url, dest_dir, f"img_{i:03d}", max_bytes)
        if path:
            results.append({"url": url, "file_path": str(path), "web_path": f"/images/{dest_dir.name}/{path.name}"})
    return results
