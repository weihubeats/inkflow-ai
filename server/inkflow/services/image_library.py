"""图片库：用户上传图片的存储、列表、删除（含图片地址抓取）。"""
import logging
import mimetypes
import re
import uuid
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

import httpx
from sqlmodel import col, select

from inkflow.core.config import settings
from inkflow.core.errors import NotFoundError
from inkflow.core.utils import to_iso
from inkflow.db import get_session
from inkflow.models import GenerationJob, ImageAsset, ParsedContent, TitleCandidate
from inkflow.services.runtime_config import get_runtime_config_typed

logger = logging.getLogger(__name__)

_ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}
_SAFE_NAME_RE = re.compile(r"[^0-9a-zA-Z\u4e00-\u9fff._-]+")
_MAX_TAGS = 10
_MAX_TAG_LEN = 20


def normalize_tags(tags: list[str] | str | None) -> list[str]:
    """标签归一化：去空白/去重/保序，单标签最多 20 字、单图最多 10 个。"""
    if tags is None:
        return []
    if isinstance(tags, str):
        # 兼容逗号/顿号/空格分隔的手填字符串
        tags = re.split(r"[,，、\s]+", tags)
    cleaned: list[str] = []
    for t in tags or []:
        t = str(t or "").strip()
        if not t or t in cleaned:
            continue
        cleaned.append(t[:_MAX_TAG_LEN])
        if len(cleaned) >= _MAX_TAGS:
            break
    return cleaned

# Content-Type → 扩展名（地址抓取时 URL 无扩展名就靠它，如 pbs.twimg.com/media/xxx?format=jpg）
_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/svg+xml": ".svg",
    "image/x-icon": ".ico",
}
# ?format=jpg 这类查询参数（Twitter 图床风格）也视为扩展名声明
_FORMAT_PARAM_EXT = {"jpg": ".jpg", "jpeg": ".jpeg", "png": ".png", "gif": ".gif", "webp": ".webp"}


def library_dir() -> Path:
    d = Path(settings.IMAGE_DIR) / "library"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _max_bytes() -> int:
    try:
        return int(get_runtime_config_typed("generate")["MAX_IMAGE_BYTES"])
    except Exception:
        return int(settings.MAX_IMAGE_BYTES)


def _check_image(filename: str, size: int) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in _ALLOWED_EXT:
        raise ValueError(f"不支持的图片格式：{ext or '未知'}（仅支持 {', '.join(sorted(_ALLOWED_EXT))}）")
    if size <= 0:
        raise ValueError("空文件无法上传")
    if size > _max_bytes():
        raise ValueError(f"图片超过大小上限（{size} > {_max_bytes()} 字节）")
    return ext


def save_upload(filename: str, content: bytes, content_type: str | None = None,
                tags: list[str] | str | None = None) -> dict:
    """保存一次上传，返回序列化后的图片库条目。"""
    size = len(content or b"")
    ext = _check_image(filename, size)
    return _store(filename, ext, content, content_type, normalize_tags(tags))


def save_from_url(url: str, tags: list[str] | str | None = None) -> dict:
    """从图片地址抓取一张图片存入图片库（支持 URL 无扩展名，靠查询参数/Content-Type 推断）。"""
    from inkflow.services.pipeline.urls import is_safe_url

    raw = (url or "").strip()
    if not raw:
        raise ValueError("图片地址不能为空")
    if not re.match(r"^[a-zA-Z]+://", raw):
        raw = "https://" + raw
    if not is_safe_url(raw):
        raise ValueError(f"不安全的图片地址：{url}")
    candidates = [raw]
    orig = _orig_quality_variant(raw)
    if orig:
        candidates.insert(0, orig)
    content, content_type, errors = b"", "", []
    for cand in candidates:
        try:
            content, content_type = _download_image(cand)
        except Exception as e:
            errors.append(str(e))
            content, content_type = b"", ""
            continue
        if content and (not content_type or content_type.startswith("image/")):
            break
        content, content_type = b"", ""
    if not content:
        raise ValueError(f"图片下载失败：{'; '.join(errors) or '响应为空'}")

    size = len(content or b"")
    if size <= 0:
        raise ValueError("下载的图片为空")
    if size > _max_bytes():
        raise ValueError(f"图片超过大小上限（{size} > {_max_bytes()} 字节）")
    if content_type and not content_type.startswith("image/"):
        raise ValueError(f"地址返回的不是图片（Content-Type: {content_type or '未知'}）")

    ext = _guess_ext_from_url(raw, content_type)
    if ext not in _ALLOWED_EXT:
        raise ValueError(f"不支持的图片格式（{content_type or '未知类型'}），仅支持 {', '.join(sorted(_ALLOWED_EXT))}）")
    filename = _filename_from_url(raw, ext)
    return _store(filename, ext, content, content_type or mimetypes.guess_type(filename)[0],
                  normalize_tags(tags))


def _download_image(url: str) -> tuple[bytes, str]:
    with httpx.Client(timeout=20, follow_redirects=True) as client:
        resp = client.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "image/*,*/*"})
        resp.raise_for_status()
        content = resp.content
    content_type = (resp.headers.get("content-type", "") or "").split(";")[0].strip().lower()
    return content, content_type


def _orig_quality_variant(url: str) -> str | None:
    """返回原图质量的地址变体（抓不到时调用方回退原地址）。

    pbs.twimg.com 按 ``name=`` 缩放图片：thumb/small/medium/large 都是压缩版，
    只有 ``name=orig`` 是原图。用户粘贴 small/medium 之类地址会导致封面模糊，
    这里自动升级到 orig。
    """
    try:
        parsed = urlparse(url)
        if (parsed.hostname or "").lower() != "pbs.twimg.com":
            return None
        q = parse_qs(parsed.query or {})
        if (q.get("name", [""])[0] or "").lower() == "orig":
            return None
        q["name"] = ["orig"]
        return urlunparse(parsed._replace(query=urlencode({k: v[0] for k, v in q.items()})))
    except Exception:
        return None


def _guess_ext_from_url(url: str, content_type: str) -> str:
    """按 URL 路径后缀 → ?format= → Content-Type 的优先级推断扩展名。"""
    try:
        parsed = urlparse(url)
        path_ext = Path(unquote(parsed.path or "")).suffix.lower()
        if path_ext in _ALLOWED_EXT:
            return path_ext
        # Twitter 图床风格：?format=jpg&name=large
        fmt = (parse_qs(parsed.query or {}).get("format", [""])[0] or "").lower().strip()
        if fmt in _FORMAT_PARAM_EXT:
            return _FORMAT_PARAM_EXT[fmt]
    except Exception:
        pass
    return _CONTENT_TYPE_EXT.get((content_type or "").lower(), "")


def _filename_from_url(url: str, ext: str) -> str:
    try:
        parsed = urlparse(url)
        base = Path(unquote(parsed.path or "")).stem.strip() or (parsed.hostname or "image")
    except Exception:
        base = "image"
    safe = _SAFE_NAME_RE.sub("_", base).strip("._")[:60] or "image"
    return f"{safe}{ext}"


def _store(filename: str, ext: str, content: bytes, content_type: str | None,
           tags: list[str] | None = None) -> dict:
    safe_base = _SAFE_NAME_RE.sub("_", Path(filename).stem).strip("._")[:60] or "image"
    stored = f"{safe_base}_{uuid.uuid4().hex[:8]}{ext}"
    dest = library_dir() / stored
    dest.write_bytes(content)
    mime = content_type or mimetypes.guess_type(stored)[0] or "application/octet-stream"
    web_path = f"/images/library/{stored}"

    session = get_session()
    try:
        asset = ImageAsset(
            filename=filename,
            web_path=web_path,
            file_path=str(dest.resolve()),
            size_bytes=len(content or b""),
            mime_type=mime,
            tags_json=tags or [],
        )
        session.add(asset)
        session.commit()
        session.refresh(asset)
        return _serialize(asset)
    finally:
        session.close()


def list_images(limit: int = 200, offset: int = 0, tags: list[str] | None = None) -> dict:
    """图片列表；传 tags 时只返回同时带齐这些标签的图片（AND）。"""
    wanted = normalize_tags(tags)
    session = get_session()
    try:
        rows = session.exec(select(ImageAsset).order_by(col(ImageAsset.id).desc())).all()
        if wanted:
            rows = [r for r in rows if all(t in (r.tags_json or []) for t in wanted)]
        total = len(rows)
        usage = cover_usage_map([r.web_path for r in rows[offset:offset + limit]])
        return {"items": [_serialize(r, usage.get(r.web_path, [])) for r in rows[offset:offset + limit]],
                "total": total}
    finally:
        session.close()


def list_tags() -> dict:
    """标签云：[{tag, count}]，按使用次数倒序。"""
    from collections import Counter

    session = get_session()
    try:
        counter: Counter[str] = Counter()
        for row in session.exec(select(ImageAsset)).all():
            counter.update(row.tags_json or [])
        items = [{"tag": t, "count": c} for t, c in counter.most_common()]
        return {"items": items, "total": len(items)}
    finally:
        session.close()


def set_tags(asset_id: int, tags: list[str] | str | None) -> dict:
    """覆盖某张图片的标签，返回更新后的条目。"""
    session = get_session()
    try:
        asset = session.get(ImageAsset, asset_id)
        if not asset:
            raise NotFoundError(f"图片 {asset_id} 不存在")
        asset.tags_json = normalize_tags(tags)
        session.add(asset)
        session.commit()
        session.refresh(asset)
        return _serialize(asset)
    finally:
        session.close()


def delete_image(asset_id: int) -> None:
    session = get_session()
    try:
        asset = session.get(ImageAsset, asset_id)
        if not asset:
            raise NotFoundError(f"图片 {asset_id} 不存在")
        try:
            p = Path(asset.file_path)
            if p.is_file():
                p.unlink()
        except OSError as e:
            logger.warning("Failed to remove library image file %s: %s", asset.file_path, e)
        # 用它做封面的任务一并解绑，避免残留无效封面引用
        for job in session.exec(
            select(GenerationJob).where(GenerationJob.cover_image == asset.web_path)
        ).all():
            job.cover_image = None
            session.add(job)
        session.delete(asset)
        session.commit()
    finally:
        session.close()


def _job_title(session, job: GenerationJob) -> str:
    """任务可用标题：选中标题 > 原文标题 > 兜底（与导出命名逻辑一致）。"""
    if job.selected_title_id:
        tc = session.get(TitleCandidate, job.selected_title_id)
        if tc and tc.text:
            return tc.text.strip()
    if job.source_id:
        parsed = session.exec(
            select(ParsedContent)
            .where(ParsedContent.source_id == job.source_id)
            .order_by(col(ParsedContent.id).desc())
        ).first()
        if parsed and parsed.title:
            return parsed.title.strip()
    return f"文章-{job.id}"


def cover_usage_map(web_paths: list[str] | None = None) -> dict[str, list[dict]]:
    """封面引用：web_path → [{job_id, title}]，供图片库标注“已被用作封面”。"""
    session = get_session()
    try:
        query = select(GenerationJob).where(GenerationJob.cover_image.is_not(None))
        if web_paths is not None:
            query = query.where(col(GenerationJob.cover_image).in_(web_paths))
        mapping: dict[str, list[dict]] = {}
        for job in session.exec(query).all():
            if not job.cover_image:
                continue
            mapping.setdefault(job.cover_image, []).append(
                {"job_id": job.id, "title": _job_title(session, job)})
        for items in mapping.values():
            items.sort(key=lambda x: x["job_id"])
        return mapping
    finally:
        session.close()


def resolve_library_file(web_path: str) -> Path | None:
    """把 /images/library/xxx 解析为磁盘路径（封面校验与导出复制共用）。"""
    if not web_path or not web_path.startswith("/images/library/"):
        return None
    name = web_path[len("/images/library/"):]
    if not name or "/" in name or ".." in name:
        return None
    p = library_dir() / name
    return p if p.is_file() else None


def _serialize(a: ImageAsset, used_by: list[dict] | None = None) -> dict:
    if used_by is None:
        used_by = cover_usage_map([a.web_path]).get(a.web_path, [])
    return {
        "id": a.id,
        "filename": a.filename,
        "web_path": a.web_path,
        "file_path": a.file_path,
        "size_bytes": a.size_bytes,
        "mime_type": a.mime_type,
        "tags": a.tags_json or [],
        "used_by": used_by,
        "created_at": to_iso(a.created_at) if a.created_at else None,
    }
