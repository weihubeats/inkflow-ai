import logging
import re

from jinja2 import Environment, FileSystemLoader
from sqlmodel import Session, update

from app.config import BASE_DIR, settings
from app.database import get_session
from app.models import (
    FetchStatus,
    GenerationJob,
    GenerationVersion,
    JobStatus,
    Source,
    TitleCandidate,
    VersionType,
)
from app.services.fetcher import FetchResult, get_fetcher
from app.services.image_service import download_images
from app.services.llm import get_llm_provider, load_json_from_llm
from app.services.parser import parse_source, parsed_to_model
from app.services.style_service import StyleService, category_label
from app.utils import markdown_to_wechat_html, utcnow

logger = logging.getLogger(__name__)
PROMPTS_DIR = str(BASE_DIR / "app" / "prompts")
_jinja_env = Environment(loader=FileSystemLoader(PROMPTS_DIR), trim_blocks=True, lstrip_blocks=True)

# Ordered processing steps shown as progress feedback on the job page.
# (key, label, percentage)
JOB_STEPS = [
    ("queued", "排队等待", 0),
    ("fetching", "正在抓取文章", 15),
    ("parsing", "正在解析文章", 22),
    ("images", "正在下载图片", 30),
    ("understanding", "正在理解文章", 35),
    ("outlining", "正在生成大纲", 50),
    ("writing", "正在生成正文", 68),
    ("rewriting", "正在重写段落", 68),
    ("titling", "正在生成标题", 85),
    ("assembling", "正在组装文章", 93),
    ("done", "已完成", 100),
    ("failed", "处理失败", 100),
]
_STEP_ORDER = {key: i for i, (key, _, _) in enumerate(JOB_STEPS)}
_STEP_LABELS = {key: label for key, label, _ in JOB_STEPS}
_STEP_PCTS = {key: pct for key, _, pct in JOB_STEPS}


def update_job_progress(job_id: int, step: str, detail: str = "") -> None:
    """Persist a processing step so the job page can show live progress.
    Uses its own session so it never interferes with the worker's long
    transaction."""
    if step not in _STEP_LABELS:
        step = "processing"
        label = "正在处理"
        pct = _STEP_PCTS.get("writing", 50)
    else:
        label = _STEP_LABELS[step]
        pct = _STEP_PCTS[step]
    session = get_session()
    try:
        session.exec(
            update(GenerationJob)
            .where(GenerationJob.id == job_id)
            .values(progress_json={"step": step, "label": label, "pct": pct, "detail": detail})
        )
        session.commit()
    except Exception:
        logger.debug("Failed to update progress for job %s", job_id, exc_info=True)
    finally:
        session.close()


class _Cancelled(Exception):
    """Raised internally when a job is cancelled mid-processing."""


def _resolve_template(name: str, category: str | None = None, source_type: str | None = None) -> tuple[str, "JinjaTemplate"]:
    """Resolve the prompt template for (name, category, source_type) to (label, template).

    Priority: active DB template matching (name, category, source_type) ->
    (name, source_type) -> (name, category) -> active global DB template
    (both empty) -> the .j2 file fallback. The label describes which template
    is actually used, e.g. ``section v1（GitHub 链接）``."""
    from jinja2 import Template as JinjaTemplate
    from sqlmodel import select as _select

    from app.database import get_session
    from app.models import PromptTemplate
    from app.services.style_service import source_type_label

    db_name = name.removesuffix(".j2")

    def _to_template(tpl: PromptTemplate) -> tuple[str, JinjaTemplate]:
        if tpl.source_type or tpl.category:
            label = f"{tpl.name} v{tpl.version}（{source_type_label(tpl.source_type)} · {category_label(tpl.category)}）"
        else:
            label = f"{tpl.name} v{tpl.version}（全局）"
        return label, JinjaTemplate(tpl.content, trim_blocks=True, lstrip_blocks=True)

    session = get_session()
    try:
        if category and source_type:
            tpl = session.exec(
                _select(PromptTemplate).where(
                    PromptTemplate.name == db_name,
                    PromptTemplate.active == True,
                    PromptTemplate.category == category,
                    PromptTemplate.source_type == source_type,
                )
            ).first()
            if tpl and tpl.content.strip():
                return _to_template(tpl)
        if source_type:
            tpl = session.exec(
                _select(PromptTemplate).where(
                    PromptTemplate.name == db_name,
                    PromptTemplate.active == True,
                    PromptTemplate.source_type == source_type,
                    (PromptTemplate.category.is_(None) | (PromptTemplate.category == "")),
                )
            ).first()
            if tpl and tpl.content.strip():
                return _to_template(tpl)
        if category:
            tpl = session.exec(
                _select(PromptTemplate).where(
                    PromptTemplate.name == db_name,
                    PromptTemplate.active == True,
                    PromptTemplate.category == category,
                    (PromptTemplate.source_type.is_(None) | (PromptTemplate.source_type == "")),
                )
            ).first()
            if tpl and tpl.content.strip():
                return _to_template(tpl)
        tpl = session.exec(
            _select(PromptTemplate).where(
                PromptTemplate.name == db_name,
                PromptTemplate.active == True,
                (PromptTemplate.category.is_(None) | (PromptTemplate.category == "")),
                (PromptTemplate.source_type.is_(None) | (PromptTemplate.source_type == "")),
            )
        ).first()
        if tpl and tpl.content.strip():
            return _to_template(tpl)
    finally:
        session.close()
    return f"{db_name}（文件默认）", _jinja_env.get_template(f"{db_name}.j2")


def _load_template(name: str, category: str | None = None):
    """Load a prompt template: DB (category-specific, then global active), then
    the .j2 file fallback."""
    _, tpl = _resolve_template(name, category)
    return tpl


class GeneratorService:
    def __init__(self):
        self.style_service = StyleService()
        self.llm = get_llm_provider()
        self.prompt_log: dict[str, str] = {}
        self.rendered_log: dict[str, str] = {}

    def _load(self, name: str, category: str | None = None, source_type: str | None = None):
        """Load a prompt template for the current job and record which template
        was actually used (source-specific / category-specific / global / file default)."""
        label, tpl = _resolve_template(name, category, source_type)
        self.prompt_log[name] = label
        return tpl

    def _record_rendered(self, name: str, content: str) -> None:
        """Record the final rendered prompt content sent to the LLM, so the job
        page can show the exact prompt (with all variables resolved)."""
        self.rendered_log[name] = content

    def process_job(self, job_id: int) -> None:
        session = get_session()
        logger.info("process_job called for job_id=%s", job_id)
        try:
                # Atomic claim: only one worker processes a 'queued' job; a duplicate
                # queue entry, a cancelled job, or an already-processed job is skipped.
                claimed = session.exec(
                    update(GenerationJob)
                    .where(
                        GenerationJob.id == job_id,
                        GenerationJob.status == JobStatus.queued.value,
                    )
                    .values(status=JobStatus.processing.value, updated_at=utcnow())
                )
                session.commit()
                if claimed.rowcount == 0:
                    logger.info("Job %s skipped: not in queued state", job_id)
                    return

                job = session.get(GenerationJob, job_id)
                if not job:
                    logger.error("Job %s not found!", job_id)
                    return

                source = session.get(Source, job.source_id)
                source_url = source.url
                needs_fetch = source.fetch_status != FetchStatus.fetched.value
                update_job_progress(job_id, "fetching" if needs_fetch else "parsing")
                if needs_fetch:
                    result = self._fetch(session, source, job_id)
                    if self._job_cancelled(job_id):
                        return
                    if result.fetch_status == FetchStatus.manual_required.value:
                        job.status = JobStatus.failed.value
                        job.error_message = "需要手动粘贴正文后重新生成"
                        job.updated_at = utcnow()
                        session.add(job)
                        session.commit()
                        update_job_progress(job_id, "failed", "需要手动粘贴正文")
                        return
                    if result.fetch_status == FetchStatus.failed.value:
                        job.status = JobStatus.failed.value
                        job.error_message = result.error_message
                        job.updated_at = utcnow()
                        session.add(job)
                        session.commit()
                        update_job_progress(job_id, "failed", "文章抓取失败")
                        return
                    update_job_progress(job_id, "parsing")

                parsed = parse_source(source)
                parsed_model = parsed_to_model(parsed, source.id)
                session.add(parsed_model)
                session.commit()

                update_job_progress(job_id, "images", "下载图片中")
                job_images = self._download_job_images(parsed, job_id)
                if job_images:
                    job.images_json = [{"url": im["url"], "file_path": im["file_path"], "web_path": im["web_path"]} for im in job_images]

                update_job_progress(job_id, "understanding")
                summary_text, key_points, key_data, angle, category = self._understand(parsed, job.user_requirements, source_type=source.source_type)
                job.understand_json = {
                    "summary": summary_text, "key_points": key_points, "key_data": key_data,
                    "angle": angle, "category": category,
                }

                style_context = self.style_service.build_style_context(
                    f"{parsed.title} {summary_text} {job.user_requirements or ''}",
                    category=category,
                )

                if (job.generation_mode or "creative") == "faithful":
                    update_job_progress(job_id, "writing", "分段忠实翻译中")
                    sections_content = self._generate_faithful(parsed, job_id=job_id)
                else:
                    update_job_progress(job_id, "outlining")
                    sections = self._outline(parsed.title, summary_text, key_points, style_context, job.user_requirements, category=category, source_content=parsed.plain_text, source_url=source_url, source_type=source.source_type)
                    update_job_progress(job_id, "writing", "整篇生成中")
                    sections_content = self._generate_article(parsed.title, summary_text, key_points, angle, sections, style_context, job.user_requirements, category=category, source_content=parsed.plain_text, key_data=key_data, source_url=source_url, source_type=source.source_type)
                update_job_progress(job_id, "titling")
                titles = self._generate_titles(summary_text, angle, style_context, job.user_requirements, category=category)

                if self._job_cancelled(job_id):
                    return

                for t in titles:
                    session.add(TitleCandidate(job_id=job_id, text=t["text"], style=t.get("style"), score=t.get("score", 7.0)))

                job.prompts_used_json = {"category": category or "", "prompts": dict(self.prompt_log), "rendered_prompts": dict(self.rendered_log)}
                job.sections_json = sections_content
                if (job.generation_mode or "creative") == "faithful":
                    article_md = self._assemble_article(sections_content, with_heading=False, images=job_images or None)
                else:
                    article_md = self._insert_images_after_intro(sections_content[0]["content"], job_images or [])
                    article_md = self._normalize_article(article_md)
                article_md = self._ensure_source_link(article_md, source_url)
                job.article_markdown = article_md
                job.article_html = markdown_to_wechat_html(article_md)
                job.summary = summary_text
                job.status = JobStatus.done.value
                job.updated_at = utcnow()

                session.add(GenerationVersion(job_id=job_id, version_type=VersionType.generated.value, title=parsed.title, content=article_md))
                session.add(job)
                session.commit()
                update_job_progress(job_id, "done", "生成完成")
                self._export_to_disk(job_id, title=parsed.title)

        except Exception as e:
                logger.exception("Job processing failed for job_id=%s", job_id)
                job = session.get(GenerationJob, job_id)
                if job:
                    if job.status == JobStatus.cancelled.value:
                        return
                    job.status = JobStatus.failed.value
                    job.error_message = str(e)[:500]
                    job.updated_at = utcnow()
                    session.add(job)
                    session.commit()
                update_job_progress(job_id, "failed", str(e)[:200])

        finally:
            session.close()

    @staticmethod
    def _export_to_disk(job_id: int, title: str | None = None) -> None:
        """生成完成后自动把最终稿 + 配图导出到本地 Markdown 目录。
        导出失败不影响任务本身（只记日志）。"""
        try:
            from app.services.export_service import export_article

            export_article(job_id, title=title)
        except Exception as e:
            logger.warning("Auto export failed for job %s: %s", job_id, e)

    def _job_cancelled(self, job_id: int) -> bool:
        """Checkpoint for cancellation: reads job status with a fresh session."""
        session = get_session()
        try:
            job = session.get(GenerationJob, job_id)
            return job is None or job.status == JobStatus.cancelled.value
        finally:
            session.close()

    def _fetch(self, session: Session, source: Source, job_id: int) -> FetchResult:
        fetcher = get_fetcher(source.url)
        result = fetcher.fetch(source.url, source_text_override=self._job_source_text_override(session, job_id))
        source.fetch_status = result.fetch_status
        source.raw_html = result.raw_html
        source.raw_text = result.raw_text
        source.metadata_json = result.metadata
        source.error_message = result.error_message
        source.updated_at = utcnow()
        session.add(source)
        session.commit()
        return result

    def _download_job_images(self, parsed, job_id: int) -> list[dict]:
        """把素材里的图片下载到 data/images/job_<id>/，返回下载成功的图片列表。"""
        urls = getattr(parsed, "images", None) or []
        if not urls:
            return []
        from pathlib import Path
        dest_dir = Path(settings.IMAGE_DIR) / f"job_{job_id}"
        return download_images(urls, dest_dir)

    def _job_source_text_override(self, session: Session, job_id: int) -> str:
        job = session.get(GenerationJob, job_id)
        return job.source_text_override if job and job.source_text_override else None

    def _understand(self, parsed, user_req: str, source_type: str = "blog") -> tuple[str, list[str], list, str, str]:
        from app.services.style_service import ARTICLE_CATEGORIES

        tpl = self._load("understand", source_type=source_type)
        prompt = tpl.render(title=parsed.title, content=parsed.plain_text[:8000],
                            user_requirements=user_req or "无特殊要求", source_type=source_type,
                            brand_name=settings.WECHAT_ACCOUNT_NAME)
        self._record_rendered("understand", prompt)
        response = self.llm.complete({"task": "understand", "prompt": prompt, "temperature": 0.7, "expect_json": True})
        try:
            data = load_json_from_llm(response)
        except Exception:
            data = {"summary": "无法理解内容摘要。", "key_points": [], "angles": [], "recommended_angle": "技术解读"}
        category = data.get("category", "")
        if category not in ARTICLE_CATEGORIES:
            category = ""
        return (data.get("summary", ""), data.get("key_points", []), data.get("key_data", []) or [],
                data.get("recommended_angle", "技术解读"), category)

    def _outline(self, title: str, summary: str, key_points: list, style_context: str, user_req: str, category: str = "", source_content: str = "", source_url: str = "", source_type: str = "blog") -> list[dict]:
        tpl = self._load("outline", category or None, source_type=source_type)
        prompt = tpl.render(title=title, summary=summary, key_points=key_points, source_type=source_type,
                            user_requirements=user_req or "无特殊要求", style_context=style_context,
                            source_content=(source_content or "")[:6000], source_url=source_url,
                            category=category or "",
                            brand_name=settings.WECHAT_ACCOUNT_NAME)
        self._record_rendered("outline", prompt)
        response = self.llm.complete({"task": "outline", "prompt": prompt, "temperature": 0.7, "expect_json": True})
        try:
            return load_json_from_llm(response).get("sections", [])
        except Exception:
            return [{"id": "section-1", "title": "开头引入", "goal": "说明为什么值得关注"},
                    {"id": "section-2", "title": "核心内容", "goal": "拆解主要信息"},
                    {"id": "section-3", "title": "结尾总结", "goal": "收束全文"}]

    @staticmethod
    def _split_faithful_chunks(text: str, max_chars: int = 2200) -> list[str]:
        """Split the source into paragraph groups small enough for one faithful
        translation call, keeping sentence continuity."""
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        chunks: list[str] = []
        cur = ""
        for p in paragraphs:
            if not cur:
                cur = p
            elif len(cur) + len(p) + 2 <= max_chars:
                cur = cur + "\n\n" + p
            else:
                chunks.append(cur)
                cur = p
        if cur:
            chunks.append(cur)
        return chunks or [text.strip()]

    def _generate_faithful(self, parsed, job_id: int = 0) -> list[dict]:
        """忠实译：把原文逐段原样翻译成中文公众号文风，不改编、不拓展、不删减。
        每个 chunk 一次 LLM 调用，结果存成 section 供后续改写、排版复用。"""
        tpl = self._load("faithful", None)
        chunks = self._split_faithful_chunks(parsed.plain_text)
        parts: list[dict] = []
        total = len(chunks)
        for i, chunk in enumerate(chunks, start=1):
            if job_id and self._job_cancelled(job_id):
                raise _Cancelled(job_id)
            if total > 1:
                update_job_progress(job_id, "writing", f"忠实翻译第 {i}/{total} 段")
            prompt = tpl.render(chunk=chunk)
            self._record_rendered(f"faithful-{i}", prompt)
            try:
                content = self.llm.complete({"task": "faithful", "prompt": prompt, "temperature": 0.3, "max_tokens": 8000})
            except Exception as e:
                logger.warning("Faithful chunk %s failed: %s, falling back to raw text", i, e)
                content = chunk
            content = self._clean_section(content, "")
            if not content:
                content = chunk
            parts.append({"id": f"faithful-{i}", "title": f"正文 {i}", "content": content})
        logger.info("Faithful mode: %d chunks translated for job %s", len(parts), job_id)
        return parts

    def _generate_article(self, title: str, summary: str, key_points: list, angle: str, sections: list, style_context: str, user_req: str, category: str = "", source_content: str = "", key_data: list | None = None, source_url: str = "", source_type: str = "blog") -> list[dict]:
        """整篇生成：一次性把整篇文章写完（含全部大纲节），从根本上避免
        分段并行生成导致的跨段重复。结果存成单个 section，供排版复用。"""
        tpl = self._load("article", category or None, source_type=source_type)
        prompt = tpl.render(title=title, summary=summary, key_points=key_points, angle=angle,
                            sections=sections, style_context=style_context,
                            user_requirements=user_req or "无特殊要求",
                            source_content=(source_content or "")[:15000], key_data=key_data or [],
                            source_url=source_url, source_type=source_type, category=category or "",
                            brand_name=settings.WECHAT_ACCOUNT_NAME)
        self._record_rendered("article", prompt)
        try:
            content = self.llm.complete({"task": "article", "prompt": prompt, "temperature": 0.7, "max_tokens": 8000})
        except Exception as e:
            logger.warning("Article generation failed: %s", e)
            content = "## 开头引入\n\n生成失败，请重试。"
        content = content.strip()
        if not content:
            content = "## 开头引入\n\n生成失败，请重试。"
        return [{"id": "article-1", "title": "", "content": content}]

    @staticmethod
    def _insert_images_after_intro(md: str, images: list[dict]) -> str:
        """把素材配图插到文章开头引入节之后（第二个 ## 标题之前）；
        找不到第二个标题时插到文末。"""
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

    @staticmethod
    def _clean_section(content: str, section_title: str) -> str:
        """Normalize model output: strip the repeated section title heading and
        stray blank lines so sections assemble into a fluent article."""
        content = content.strip()
        if not content:
            return content
        title_variants = {
            section_title,
            f"# {section_title}",
            f"## {section_title}",
            f"### {section_title}",
        }
        lines = content.splitlines()
        # Drop a leading line that just repeats the section title
        if lines and lines[0].strip() in title_variants:
            lines = lines[1:]
        # Drop any later line that repeats the same title heading
        kept: list[str] = []
        for ln in lines:
            if ln.strip() in title_variants:
                continue
            kept.append(ln.rstrip())
        return "\n".join(kept).strip()

    def _generate_titles(self, summary: str, angle: str, style_context: str, user_req: str, category: str = "") -> list[dict]:
        tpl = self._load("titles", category or None)
        prompt = tpl.render(title="", summary=summary, angle=angle, style_context=style_context,
                            user_requirements=user_req or "无特殊要求",
                            brand_name=settings.WECHAT_ACCOUNT_NAME)
        self._record_rendered("titles", prompt)
        response = self.llm.complete({"task": "titles", "prompt": prompt, "temperature": 0.7, "expect_json": True})
        try:
            titles = load_json_from_llm(response).get("titles", [])
        except Exception:
            titles = [{"text": f"模拟标题 {i}", "style": "通用", "score": 7.0} for i in range(1, 11)]
        while len(titles) < 10:
            titles.append({"text": f"补充标题 {len(titles)+1}", "style": "通用", "score": 6.0})
        return titles[:10]

    def _assemble_article(self, sections: list[dict], with_heading: bool = True, images: list[dict] | None = None) -> str:
        parts: list[str] = []
        for idx, sec in enumerate(sections):
            content = sec.get("content", "")
            title = sec.get("title", "")
            if with_heading and title and not content.lstrip().startswith("#"):
                parts.append(f"## {title}\n")
            parts.append(content)
            # 把素材图片贴到开头引入段之后，作为文章配图
            if images and idx == 0:
                for im in images:
                    parts.append(f"![配图]({im['web_path']})")
            parts.append("")
        md = "\n".join(parts)
        return self._normalize_article(md)

    _COPYRIGHT_LINE_RE = re.compile(r"(?mi)^\s*(?:©|版权(?:所有|声明|归|维护)|作者[\s:：]*|By\s).*$")
    _SERIES_FRAMING_RE = re.compile(r"(?mi)^(?:这是|本文是|这篇文章是|此为|此篇是).{0,24}(?:系列的第?|系列(?:之|中)?).{0,60}.*$")

    @staticmethod
    def _ensure_source_link(md: str, source_url: str) -> str:
        """GitHub 来源的素材，若正文里没出现来源地址，就在结尾补一条项目地址。
        避免 AI 只写"去 GitHub 看看"而没有真实链接。"""
        if not source_url or "github.com" not in source_url:
            return md
        if source_url in md:
            return md
        footer = settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME)
        link_line = f"\n\n**项目地址**：[{source_url}]({source_url})"
        if footer in md:
            return md.replace(footer, f"{link_line}\n\n{footer}")
        return md.rstrip() + link_line

    @staticmethod
    def _normalize_article(md: str) -> str:
        # 去掉模型随手编的版权/署名行（如“© 2024 技术博主，版权所有”），统一用配置里的公众号署名
        md = GeneratorService._COPYRIGHT_LINE_RE.sub("", md)
        # 去掉“这是 XX 系列的第 N 部分……”这类元信息开头，避免泄露转发痕迹
        md = GeneratorService._SERIES_FRAMING_RE.sub("", md)
        md = re.sub(r"(?m)^\s*$", "", md)
        md = re.sub(r"\n\n\n+", "\n\n", md).strip()
        footer = settings.WECHAT_FOOTER.format(account=settings.WECHAT_ACCOUNT_NAME)
        return md + "\n\n" + footer

    def rewrite_section(self, job_id: int, section_id: str, instruction: str) -> dict:
        update_job_progress(job_id, "rewriting", f"重写段落 {section_id}")
        session = get_session()
        try:
            return self._rewrite_section(session, job_id, section_id, instruction)
        finally:
            session.close()
            update_job_progress(job_id, "done", "重写完成")

    def _rewrite_section(self, session: Session, job_id: int, section_id: str, instruction: str) -> dict:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")
        sections = job.sections_json or []
        category = (job.understand_json or {}).get("category") or ""
        for sec in sections:
            if sec.get("id") == section_id:
                tpl = self._load("rewrite", category or None)
                prompt = tpl.render(section_title=sec.get("title", ""), section_content=sec.get("content", ""),
                                    instruction=instruction, style_context="",
                                    brand_name=settings.WECHAT_ACCOUNT_NAME)
                self._record_rendered("rewrite", prompt)
                try:
                    new_content = self.llm.complete({"task": "rewrite", "prompt": prompt, "temperature": 0.7})
                except Exception as e:
                    new_content = sec.get("content", "") + f"\n\n[改写失败: {e}]"
                sec["content"] = new_content
                break
        job.sections_json = sections
        source = session.get(Source, job.source_id) if job.source_id else None
        if (job.generation_mode or "creative") == "faithful":
            article_md = self._assemble_article(sections, with_heading=False, images=job.images_json or None)
        elif sections and sections[0].get("id") == "article-1":
            article_md = self._insert_images_after_intro(sections[0].get("content", ""), job.images_json or [])
            article_md = self._normalize_article(article_md)
        else:
            article_md = self._assemble_article(sections, with_heading=True, images=job.images_json or None)
        article_md = self._ensure_source_link(article_md, source.url if source else "")
        job.article_markdown = article_md
        job.article_html = markdown_to_wechat_html(job.article_markdown)
        job.prompts_used_json = {
            "category": category,
            "prompts": {**(job.prompts_used_json or {}).get("prompts", {}), "rewrite": self.prompt_log.get("rewrite", "")},
            "rendered_prompts": {**(job.prompts_used_json or {}).get("rendered_prompts", {}), "rewrite": self.rendered_log.get("rewrite", "")},
        }
        job.updated_at = utcnow()
        session.add(job)
        session.add(GenerationVersion(job_id=job_id, version_type=VersionType.rewrite.value,
                                      title=job.article_markdown[:60], content=job.article_markdown))
        session.commit()
        return {"sections": sections, "article_markdown": job.article_markdown, "article_html": job.article_html}

    def save_final_content(self, job_id: int, final_content: str, selected_title_id: int | None) -> None:
        session = get_session()
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")
        job.final_content = final_content
        if selected_title_id:
            job.selected_title_id = selected_title_id
        job.updated_at = utcnow()
        session.add(job)
        if selected_title_id:
            tc = session.get(TitleCandidate, selected_title_id)
            if tc:
                tc.selected = True
                session.add(tc)
        session.add(GenerationVersion(job_id=job_id, version_type=VersionType.final.value, content=final_content))
        session.commit()
        try:
            from app.services.export_service import export_article

            export_article(job_id)
        except Exception as e:
            logger.warning("Auto export failed for job %s after save final: %s", job_id, e)


def rewrite_section(job_id: int, section_id: str, instruction: str) -> dict:
    return GeneratorService().rewrite_section(job_id, section_id, instruction)


def save_final_content(job_id: int, final_content: str, selected_title_id: int | None) -> None:
    GeneratorService().save_final_content(job_id, final_content, selected_title_id)
