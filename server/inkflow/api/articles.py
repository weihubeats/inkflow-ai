"""文章列表 API：以后端导出目录（ARTICLE_OUTPUT_DIR）为文章库。

任务保存终稿/导出后 Markdown 落到该目录，这里即为文章列表的数据来源；
同时关联回生成任务（GenerationJob.exported_file_path），支持双向跳转。
"""
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse
from sqlmodel import select

from inkflow.core.errors import NotFoundError
from inkflow.db import get_session
from inkflow.models import GenerationJob
from inkflow.services.pipeline.export import _default_output_dir

router = APIRouter()

_IMAGE_MD_RE = re.compile(r"!\[[^\]]*\]\(\s*(\./images/[^)\s]+|/images/[^)\s]+)\s*\)")


def _output_dir() -> Path:
    d = _default_output_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _check_filename(filename: str) -> str:
    name = (filename or "").strip()
    if not name or Path(name).name != name or not name.endswith(".md"):
        raise ValueError(f"非法的文件名：{filename}")
    return name


def _job_map_by_basename() -> dict[str, int]:
    """exported_file_path 的 basename → job id，用于文章关联回任务。"""
    session = get_session()
    try:
        rows = session.exec(select(GenerationJob.id, GenerationJob.exported_file_path)).all()
        mapping: dict[str, int] = {}
        for job_id, exported in rows:
            if exported:
                mapping.setdefault(Path(exported).name, job_id)
        return mapping
    finally:
        session.close()


def _cover_of(content: str) -> str | None:
    """取正文第一张配图，转成可直接展示的 URL（走本 API 的 images serving）。"""
    m = _IMAGE_MD_RE.search(content or "")
    if not m:
        return None
    ref = m.group(1).split("?")[0]
    if ref.startswith("./images/"):
        rel = ref[len("./images/"):]
    elif ref.startswith("/images/"):
        rel = ref[len("/images/"):]
    else:
        return None
    if not rel or ".." in rel:
        return None
    return f"/api/v1/articles/images/{rel}"


def _serialize_file(md_path: Path, job_map: dict[str, int]) -> dict:
    st = md_path.stat()
    try:
        content = md_path.read_text(encoding="utf-8")
    except OSError:
        content = ""
    return {
        "filename": md_path.name,
        "title": md_path.stem,
        "size_bytes": st.st_size,
        "word_count": len(re.sub(r"\s", "", content)),
        "cover": _cover_of(content),
        "job_id": job_map.get(md_path.name),
        "updated_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
    }


@router.get("/articles")
def list_articles(limit: int = 20, offset: int = 0, q: str | None = None):
    out = _output_dir()
    job_map = _job_map_by_basename()
    files = sorted(out.glob("*.md"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    kw = (q or "").strip().lower()
    if kw:
        files = [p for p in files if kw in p.stem.lower()]
    limit = min(max(limit, 1), 500)
    offset = max(offset, 0)
    items = [_serialize_file(p, job_map) for p in files[offset:offset + limit]]
    return {"items": items, "total": len(files)}


@router.get("/articles/images/{img_path:path}")
def get_article_image(img_path: str):
    """导出目录 images/ 下的配图 serving（文章预览/封面展示用，防目录穿越）。

    注意：必须注册在 /articles/{filename} 之前，否则 /articles/images/xxx
    会被 filename 路由先匹配到。
    """
    if not img_path or ".." in img_path or img_path.startswith("/"):
        raise ValueError(f"非法的图片路径：{img_path}")
    resolved = (_output_dir() / "images" / img_path).resolve()
    if not str(resolved).startswith(str((_output_dir() / "images").resolve())) or not resolved.is_file():
        raise NotFoundError(f"图片 {img_path} 不存在")
    return FileResponse(resolved)


@router.get("/articles/{filename}")
def get_article(filename: str):
    name = _check_filename(filename)
    md_path = _output_dir() / name
    if not md_path.is_file():
        raise NotFoundError(f"文章 {name} 不存在")
    return {**_serialize_file(md_path, _job_map_by_basename()),
            "content": md_path.read_text(encoding="utf-8")}


@router.delete("/articles/{filename}")
def delete_article(filename: str):
    name = _check_filename(filename)
    md_path = _output_dir() / name
    if not md_path.is_file():
        raise NotFoundError(f"文章 {name} 不存在")
    # 关联任务的导出一并清理（md + 该任务的配图目录），并解绑 exported_file_path
    session = get_session()
    try:
        job = session.exec(
            select(GenerationJob).where(GenerationJob.exported_file_path == str(md_path))
        ).first()
        if job is None:
            for cand in session.exec(select(GenerationJob)).all():
                if cand.exported_file_path and Path(cand.exported_file_path).name == name:
                    job = cand
                    break
        if job is not None:
            from inkflow.services.pipeline.export import remove_exported_article

            remove_exported_article(job)
            job.exported_file_path = None
            session.add(job)
            session.commit()
        elif md_path.exists():
            md_path.unlink()
    finally:
        session.close()
    return {"ok": True}
