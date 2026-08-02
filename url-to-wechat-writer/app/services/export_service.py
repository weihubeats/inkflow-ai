import logging
import re
import shutil
from pathlib import Path

from sqlmodel import select

from app.config import BASE_DIR, settings
from app.database import get_session
from app.models import GenerationJob, ParsedContent, TitleCandidate

logger = logging.getLogger(__name__)

# 文件名里不允许出现的字符（跨平台），替换成空格
_FORBIDDEN_CHARS = re.compile(r'[\\/:*?"<>|\u0000-\u001f]')
_WS_RE = re.compile(r"\s+")


def _safe_filename(title: str) -> str:
    """把标题清理成安全文件名，保留中文与常规标点。"""
    name = _FORBIDDEN_CHARS.sub(" ", title or "").strip()
    name = _WS_RE.sub(" ", name).strip()
    return name or "untitled-article"


def _resolve_path(rel: str | Path) -> Path:
    """把库里记录的相对路径（相对项目根目录）解析为绝对路径。"""
    p = Path(rel)
    return p if p.is_absolute() else BASE_DIR / p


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


def _copy_images(session, job: GenerationJob, output_dir: Path) -> str:
    """把任务下载好的素材图片复制到 <output_dir>/images/<job_dir>/，
    返回改写成本地相对路径引用后的 Markdown。"""
    content = (job.final_content or job.article_markdown or "").strip()
    images_root = output_dir / "images"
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
    return content


def _rewrite_image_refs(md: str) -> str:
    """把正文里 `![alt](/images/<job_dir>/<file>)` 改成相对路径
    `![alt](./images/<job_dir>/<file>)`，保证导出目录是同构的。"""
    return md.replace("](/images/", "](./images/")


def export_article(job_id: int, output_dir: str | Path | None = None, title: str | None = None) -> str | None:
    """把任务最终文章导出到本地 Markdown 目录，配图一并复制。

    返回写入的 Markdown 绝对路径；任务无内容时返回 None。"""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")
        content = (job.final_content or job.article_markdown or "").strip()
        if not content:
            return None

        out_dir = Path(output_dir) if output_dir else Path(settings.ARTICLE_OUTPUT_DIR)
        out_dir = out_dir if out_dir.is_absolute() else BASE_DIR / out_dir
        out_dir.mkdir(parents=True, exist_ok=True)

        md = _rewrite_image_refs(_copy_images(session, job, out_dir))
        safe_title = _safe_filename(title or _resolve_title(session, job))
        dest = out_dir / f"{safe_title}.md"

        # 标题变化时清掉旧的导出文件，避免目录里出现多份
        old = job.exported_file_path
        if old:
            old_path = _resolve_path(old)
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
    except Exception:
        logger.exception("Export failed for job_id=%s", job_id)
        raise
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
    images_root = Path(output_dir) if output_dir else Path(settings.ARTICLE_OUTPUT_DIR)
    images_root = images_root if images_root.is_absolute() else BASE_DIR / images_root
    images_root = images_root / "images"
    for img in job.images_json or []:
        web = str(img.get("web_path", "") or "")
        if web.startswith("/images/"):
            parts = web.split("/")
            if len(parts) >= 3:
                d = images_root / parts[2]
                if d.exists():
                    shutil.rmtree(d, ignore_errors=True)