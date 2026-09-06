"""AI 媒体库：提示词 + 效果图/视频的存储、列表、更新、删除。"""
import logging
import mimetypes
import re
import uuid
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from sqlmodel import col, select

from inkflow.core.config import settings
from inkflow.core.errors import NotFoundError
from inkflow.core.utils import to_iso
from inkflow.db import get_session
from inkflow.models import AiMedia
from inkflow.services.runtime_config import get_runtime_config_typed

logger = logging.getLogger(__name__)

_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}
_VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v"}
_SAFE_NAME_RE = re.compile(r"[^0-9a-zA-Z\u4e00-\u9fff._-]+")

_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/svg+xml": ".svg",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-m4v": ".m4v",
}


def media_dir() -> Path:
    d = Path(settings.IMAGE_DIR) / "ai_media"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _max_bytes(kind: str) -> int:
    if kind == "video":
        return int(getattr(settings, "MAX_VIDEO_BYTES", 200_000_000))
    try:
        return int(get_runtime_config_typed("generate")["MAX_IMAGE_BYTES"])
    except Exception:
        return int(settings.MAX_IMAGE_BYTES)


def _kind_of_ext(ext: str) -> str | None:
    if ext in _IMAGE_EXT:
        return "image"
    if ext in _VIDEO_EXT:
        return "video"
    return None


def _check_file(filename: str, size: int) -> tuple[str, str]:
    ext = Path(filename or "").suffix.lower()
    kind = _kind_of_ext(ext)
    if not kind:
        allowed = sorted(_IMAGE_EXT | _VIDEO_EXT)
        raise ValueError(f"不支持的文件格式：{ext or '未知'}（仅支持 {', '.join(allowed)}）")
    if size <= 0:
        raise ValueError("空文件无法上传")
    if size > _max_bytes(kind):
        raise ValueError(f"文件超过大小上限（{size} > {_max_bytes(kind)} 字节）")
    return ext, kind


def _resolve_source(session, source_id: int | None) -> None:
    """校验图生视频的源图片：必须存在且为图片类型。"""
    if source_id is None:
        return
    src = session.get(AiMedia, source_id)
    if not src:
        raise ValueError(f"源图片 {source_id} 不存在")
    if src.kind != "image":
        raise ValueError("源媒体必须是图片（图生视频流程）")


def save_upload(filename: str, content: bytes, content_type: str | None = None,
                prompt: str = "", model: str | None = None,
                source_id: int | None = None) -> dict:
    if not (prompt or "").strip():
        raise ValueError("提示词不能为空（必填）")
    size = len(content or b"")
    ext, kind = _check_file(filename, size)
    return _store(filename, ext, kind, content,
                  content_type or mimetypes.guess_type(filename)[0],
                  prompt=prompt, model=model, source_id=source_id)


def save_from_url(url: str, prompt: str = "", model: str | None = None,
                  source_id: int | None = None) -> dict:
    from inkflow.services.pipeline.urls import is_safe_url

    raw = (url or "").strip()
    if not raw:
        raise ValueError("媒体地址不能为空")
    if not (prompt or "").strip():
        raise ValueError("提示词不能为空（必填）")
    if not re.match(r"^[a-zA-Z]+://", raw):
        raw = "https://" + raw
    if not is_safe_url(raw):
        raise ValueError(f"不安全的媒体地址：{url}")
    try:
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            resp = client.get(raw, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            content = resp.content
        content_type = (resp.headers.get("content-type", "") or "").split(";")[0].strip().lower()
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"媒体下载失败：{e}") from e

    size = len(content or b"")
    if size <= 0:
        raise ValueError("下载的文件为空")
    ext = _guess_ext(raw, content_type)
    kind = _kind_of_ext(ext)
    if not kind:
        raise ValueError(f"不支持的媒体格式（{content_type or '未知类型'}）")
    if size > _max_bytes(kind):
        raise ValueError(f"文件超过大小上限（{size} > {_max_bytes(kind)} 字节）")
    filename = _filename_from_url(raw, ext)
    return _store(filename, ext, kind, content,
                  content_type or mimetypes.guess_type(filename)[0],
                  prompt=prompt, model=model, source_id=source_id)


def _guess_ext(url: str, content_type: str) -> str:
    try:
        parsed = urlparse(url)
        path_ext = Path(unquote(parsed.path or "")).suffix.lower()
        if _kind_of_ext(path_ext):
            return path_ext
        fmt = (parse_qs(parsed.query or {}).get("format", [""])[0] or "").lower().strip()
        if fmt in ("jpg", "jpeg", "png", "gif", "webp"):
            return "." + fmt
    except Exception:
        pass
    return _CONTENT_TYPE_EXT.get((content_type or "").lower(), "")


def _filename_from_url(url: str, ext: str) -> str:
    try:
        parsed = urlparse(url)
        base = Path(unquote(parsed.path or "")).stem.strip() or (parsed.hostname or "media")
    except Exception:
        base = "media"
    safe = _SAFE_NAME_RE.sub("_", base).strip("._")[:60] or "media"
    return f"{safe}{ext}"


def _store(filename: str, ext: str, kind: str, content: bytes, content_type: str | None,
           prompt: str = "", model: str | None = None,
           source_id: int | None = None) -> dict:
    safe_base = _SAFE_NAME_RE.sub("_", Path(filename).stem).strip("._")[:60] or "media"
    stored = f"{safe_base}_{uuid.uuid4().hex[:8]}{ext}"
    dest = media_dir() / stored
    dest.write_bytes(content)
    mime = content_type or mimetypes.guess_type(stored)[0] or "application/octet-stream"
    web_path = f"/images/ai_media/{stored}"
    session = get_session()
    try:
        if source_id is not None and kind != "video":
            raise ValueError("只有视频可以关联源图片")
        _resolve_source(session, source_id)
        row = AiMedia(
            kind=kind,
            filename=filename,
            web_path=web_path,
            file_path=str(dest.resolve()),
            size_bytes=len(content or b""),
            mime_type=mime,
            prompt=(prompt or "").strip(),
            model=(model or "").strip() or None,
            source_id=source_id,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _serialize(row, session=session)
    finally:
        session.close()


def list_media(kind: str | None = None, q: str | None = None,
               limit: int = 20, offset: int = 0, source_id: int | None = None) -> dict:
    session = get_session()
    try:
        rows = session.exec(select(AiMedia).order_by(col(AiMedia.id).desc())).all()
        if kind in ("image", "video"):
            rows = [r for r in rows if r.kind == kind]
        if source_id is not None:
            rows = [r for r in rows if r.source_id == source_id]
        kw = (q or "").strip().lower()
        if kw:
            rows = [r for r in rows if kw in (r.prompt or "").lower() or kw in (r.filename or "").lower()]
        total = len(rows)
        return {"items": [_serialize(r, session=session) for r in rows[offset:offset + limit]], "total": total}
    finally:
        session.close()


_UNSET: object = object()


def update_media(asset_id: int, prompt: str | None = None, model: str | None = None,
                 source_id: int | None | object = _UNSET) -> dict:
    session = get_session()
    try:
        row = session.get(AiMedia, asset_id)
        if not row:
            raise NotFoundError(f"媒体 {asset_id} 不存在")
        if prompt is not None:
            row.prompt = prompt.strip()
        if model is not None:
            row.model = model.strip() or None
        if source_id is not _UNSET:
            if source_id is not None and row.kind != "video":
                raise ValueError("只有视频可以关联源图片")
            _resolve_source(session, source_id)  # type: ignore[arg-type]
            row.source_id = source_id  # type: ignore[assignment]
        session.add(row)
        session.commit()
        session.refresh(row)
        return _serialize(row, session=session)
    finally:
        session.close()


def delete_media(asset_id: int) -> None:
    session = get_session()
    try:
        row = session.get(AiMedia, asset_id)
        if not row:
            raise NotFoundError(f"媒体 {asset_id} 不存在")
        try:
            p = Path(row.file_path)
            if p.is_file():
                p.unlink()
        except OSError as e:
            logger.warning("Failed to remove ai media file %s: %s", row.file_path, e)
        # 子记录（基于此图生成的视频）解除关联后保留
        for child in session.exec(select(AiMedia).where(AiMedia.source_id == asset_id)).all():
            child.source_id = None
            session.add(child)
        session.delete(row)
        session.commit()
    finally:
        session.close()


def _serialize(r: AiMedia, session=None) -> dict:
    source = None
    derived_count = 0
    if session is not None:
        if r.source_id:
            src = session.get(AiMedia, r.source_id)
            if src:
                source = {"id": src.id, "filename": src.filename,
                          "web_path": src.web_path, "kind": src.kind}
        derived_count = len(session.exec(
            select(AiMedia.id).where(AiMedia.source_id == r.id)).all())
    return {
        "id": r.id,
        "kind": r.kind,
        "filename": r.filename,
        "web_path": r.web_path,
        "file_path": r.file_path,
        "size_bytes": r.size_bytes,
        "mime_type": r.mime_type,
        "prompt": r.prompt or "",
        "model": r.model,
        "source_id": r.source_id,
        "source": source,
        "derived_count": derived_count,
        "created_at": to_iso(r.created_at) if r.created_at else None,
    }
