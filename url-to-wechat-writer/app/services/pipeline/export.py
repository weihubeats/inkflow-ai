"""导出：把任务最终稿 + 配图写到本地 Markdown 目录（默认 wechat-tech-articles）。"""
import logging
import re
import shutil
from pathlib import Path

from sqlmodel import select

from app.models import GenerationJob, ParsedContent, TitleCandidate
from app.db import get_session
from app.core.errors import NotFoundError
from app.services.runtime_config import get_runtime_config_typed

logger = logging.getLogger(__name__)

# 文件名里不允许出现的字符（跨平台），替换成空格
_FORBIDDEN_CHARS = re.compile(r'[\\/:*?"<>|\u0000-\u001f]')
_WS_RE = re.compile(r"\s+")


def _safe_filename(title: str) -> str:
    name = _FORBIDDEN_CHARS.sub(" ", title or "").strip()
    name = _WS_RE.sub(" ", name).strip()
    return name or "untitled-article"


def _default_output_dir() -> Path:
    out = Path(str(get_runtime_config_typed("generate")["ARTICLE_OUTPUT_DIR"]))
    return out if out.is_absolute() else Path(__file__).resolve().parents[3] / out


def _resolve_path(rel: str | Path) -> Path:
    """把库里记录的相对路径（相对项目根目录）解析为绝对路径。"""
    p = Path(rel)
    return p if p.is_absolute() else Path(__file__).resolve().parents[3] / p


def _resolve_title(session, job: GenerationJob) -> str:
    """取文章标题：已选中的候选标题 > 解析出的原文标题 > 兜底。"""
    if job.selected_title_id:
        tc = session.get(TitleCandidate, job.selected_title_id)
        if tc and tc.text:
            return tc.text.strip()
    if job.source_id:
        parsed = session.exec(
            select(ParsedContent)
            .where(ParsedContent.source_id == job.source_id)
            .order_by(ParsedContent.id.desc())
        ).first()
        if parsed and parsed.title:
            return parsed.title.strip()
    return f"文章-{job.id}"


def _copy_images(job: GenerationJob, out_dir: Path) -> None:
    """把任务下载好的素材图片复制到 <out_dir>/images/<job_dir>/。"""
    images_root = out_dir / "images"
    for im in job.images_json or []:
        file_path = im.get("file_path")
        if not file_path:
            continue
        src = _resolve_path(file_path)
        if not src.is_file():
            continue
        web = str(im.get("web_path", "") or "")
        job_dir = src.parent.name
        if web.startswith("/images/"):
            parts = web.split("/")
            if len(parts) >= 3:
                job_dir = parts[2]
        dst_dir = images_root / job_dir
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / src.name
        if not dst.exists():
            shutil.copy2(src, dst)


def _rewrite_image_refs(md: str) -> str:
    """把 `![alt](/images/<job_dir>/<file>)` 改成相对路径引用，导出目录自包含。"""
    return md.replace("](/images/", "](./images/")


def export_article(job_id: int, output_dir: str | Path | None = None, title: str | None = None) -> str | None:
    """导出任务文章到 Markdown 目录，配图一并复制。

    返回写入的 Markdown 绝对路径；任务无内容时返回 None。"""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        content = (job.final_content or job.article_markdown or "").strip()
        if not content:
            return None

        dest_dir = Path(output_dir) if output_dir else _default_output_dir()
        dest_dir = dest_dir if dest_dir.is_absolute() else _resolve_path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)

        _copy_images(job, dest_dir)
        md = _rewrite_image_refs(content)
        safe_title = _safe_filename(title or _resolve_title(session, job))
        dest = dest_dir / f"{safe_title}.md"

        # 标题变化时清掉旧的导出文件，避免目录里出现多份
        if job.exported_file_path:
            old_path = _resolve_path(job.exported_file_path)
            if old_path != dest and old_path.exists():
                try:
                    old_path.unlink()
                except OSError as e:
                    logger.warning("Failed to remove old export %s: %s", old_path, e)

        dest.write_text(md, encoding="utf-8")
        logger.info("Exported job %s to %s", job_id, dest)

        job.exported_file_path = str(dest)
        session.add(job)
        session.commit()
        return str(dest)
    finally:
        session.close()


def remove_exported_article(job: GenerationJob, output_dir: str | Path | None = None) -> None:
    """删除任务导出到本地的 Markdown 与对应 images/ 子目录。"""
    if not job:
        return
    if job.exported_file_path:
        md_path = _resolve_path(job.exported_file_path)
        if md_path.exists():
            try:
                md_path.unlink()
            except OSError as e:
                logger.warning("Failed to remove exported file %s: %s", md_path, e)
    images_root = (Path(output_dir) if output_dir else _default_output_dir()) / "images"
    for img in job.images_json or []:
        web = str(img.get("web_path", "") or "")
        if web.startswith("/images/"):
            parts = web.split("/")
            if len(parts) >= 3:
                d = images_root / parts[2]
                if d.exists():
                    shutil.rmtree(d, ignore_errors=True)
