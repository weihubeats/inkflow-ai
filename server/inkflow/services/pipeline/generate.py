"""LLM 生成阶段：理解 → 大纲 → 正文 → 标题（创作模式），或逐段忠实译。

每个阶段只负责「渲染 prompt → 调 LLM → 解析结果」；编排、进度与取消
由 runner 负责。使用过的模板与最终渲染出的 prompt 会记录在
``StageRecorder``，存进任务的 prompts_used_json 供排查。
"""
import logging
from dataclasses import dataclass, field

from inkflow.core.constants import (
    ARTICLE_MAX_TOKENS,
    ARTICLE_SOURCE_CHARS,
    FAITHFUL_CHUNK_CHARS,
    FAITHFUL_MAX_TOKENS,
    OUTLINE_SOURCE_CHARS,
    TITLE_CANDIDATE_COUNT,
    UNDERSTAND_CONTENT_CHARS,
)
from inkflow.services.llm import BaseLLMProvider, load_json_from_llm
from inkflow.services.prompts import render as render_prompt
from inkflow.services.runtime_config import get_runtime_config_typed

logger = logging.getLogger(__name__)


class PipelineCancelled(Exception):
    """任务在处理中途被取消，runner 捕获后静默退出。"""


@dataclass
class StageRecorder:
    used: dict[str, str] = field(default_factory=dict)
    rendered: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def warn(self, msg: str) -> None:
        """记录阶段降级告警，随 snapshot 落库到任务 prompts_used_json，供排查展示。"""
        if msg not in self.warnings:
            self.warnings.append(msg)

    def snapshot(self) -> dict:
        return {"prompts": dict(self.used), "rendered_prompts": dict(self.rendered),
                "warnings": list(self.warnings)}


def _brand_name() -> str:
    return str(get_runtime_config_typed("generate")["WECHAT_ACCOUNT_NAME"])


def _record_rendered(recorder: StageRecorder, key: str, prompt: str) -> None:
    recorder.rendered[key] = prompt


def _short_err(e: Exception, limit: int = 200) -> str:
    """异常信息截短（LLM 错误里常带大段原始响应），用于落库展示。"""
    text = " ".join(str(e).split())
    return text[:limit] + ("…" if len(text) > limit else "") or type(e).__name__


class GenerationStages:
    def __init__(self, llm: BaseLLMProvider, recorder: StageRecorder | None = None):
        self.llm = llm
        self.recorder = recorder or StageRecorder()

    # ------------------------------------------------------------------
    # 创作模式
    # ------------------------------------------------------------------

    def understand(self, parsed, user_req: str, source_type: str) -> dict:
        """理解素材：返回 summary / key_points / key_data / angle / category。"""
        prompt = render_prompt(
            "understand", scope=source_type,
            title=parsed.title, content=parsed.plain_text[:UNDERSTAND_CONTENT_CHARS],
            user_requirements=user_req or "无特殊要求", source_type=source_type,
            brand_name=_brand_name(),
        )
        _record_rendered(self.recorder, "understand", prompt)
        self.recorder.used["understand"] = f"understand（{source_type or '全局'}）"
        try:
            data = load_json_from_llm(self.llm.complete(
                {"task": "understand", "prompt": prompt, "temperature": 0.7, "expect_json": True}))
        except Exception as e:
            logger.exception("Understand stage failed, using fallback summary")
            self.recorder.warn(f"素材理解失败（{_short_err(e)}），已用兜底摘要，建议重新生成")
            data = {"summary": "无法理解内容摘要。", "key_points": [], "angles": [], "recommended_angle": "技术解读"}

        from inkflow.core.constants import ARTICLE_CATEGORIES

        category = data.get("category", "")
        if category not in ARTICLE_CATEGORIES:
            category = ""
        return {
            "summary": data.get("summary", ""),
            "key_points": data.get("key_points", []),
            "key_data": data.get("key_data", []) or [],
            "angle": data.get("recommended_angle", "技术解读"),
            "category": category,
        }

    def outline(self, title: str, summary: str, key_points: list, style_context: str,
                user_req: str, category: str, source_content: str, source_url: str,
                source_type: str) -> list[dict]:
        prompt = render_prompt(
            "outline", scope=source_type,
            title=title, summary=summary, key_points=key_points, source_type=source_type,
            user_requirements=user_req or "无特殊要求", style_context=style_context,
            source_content=(source_content or "")[:OUTLINE_SOURCE_CHARS], source_url=source_url,
            category=category or "", brand_name=_brand_name(),
        )
        _record_rendered(self.recorder, "outline", prompt)
        self.recorder.used["outline"] = f"outline（{category or '全局'}·{source_type or '全局'}）"
        try:
            return load_json_from_llm(self.llm.complete(
                {"task": "outline", "prompt": prompt, "temperature": 0.7, "expect_json": True})).get("sections", [])
        except Exception as e:
            logger.exception("Outline stage failed, using fallback sections")
            self.recorder.warn(f"大纲生成失败（{_short_err(e)}），已用兜底三段式，建议重新生成")
            return [{"id": "section-1", "title": "开头引入", "goal": "说明为什么值得关注"},
                    {"id": "section-2", "title": "核心内容", "goal": "拆解主要信息"},
                    {"id": "section-3", "title": "结尾总结", "goal": "收束全文"}]

    def article(self, title: str, summary: str, key_points: list, angle: str, sections: list,
                style_context: str, user_req: str, category: str, source_content: str,
                key_data: list, source_url: str, source_type: str) -> str:
        """整篇生成：一次性写完全部大纲节，避免分段导致的跨段重复。"""
        prompt = render_prompt(
            "article", scope=source_type,
            title=title, summary=summary, key_points=key_points, angle=angle,
            sections=sections, style_context=style_context,
            user_requirements=user_req or "无特殊要求",
            source_content=(source_content or "")[:ARTICLE_SOURCE_CHARS], key_data=key_data or [],
            source_url=source_url, source_type=source_type, category=category or "",
            brand_name=_brand_name(),
        )
        _record_rendered(self.recorder, "article", prompt)
        self.recorder.used["article"] = f"article（{category or '全局'}·{source_type or '全局'}）"
        try:
            content = self.llm.complete(
                {"task": "article", "prompt": prompt, "temperature": 0.7, "max_tokens": ARTICLE_MAX_TOKENS})
        except Exception as e:
            logger.exception("Article generation failed, using placeholder content")
            self.recorder.warn(f"正文生成失败（{_short_err(e)}），建议稍后重新生成")
            content = "## 开头引入\n\n生成失败，请重试。"
        content = content.strip()
        if not content:
            self.recorder.warn("正文生成返回空内容，建议重新生成")
            return "## 开头引入\n\n生成失败，请重试。"
        return content

    def titles(self, summary: str, angle: str, style_context: str, user_req: str,
               category: str, key_data: list | None = None) -> list[dict]:
        prompt = render_prompt(
            "titles",
            title="", summary=summary, angle=angle, style_context=style_context,
            user_requirements=user_req or "无特殊要求", brand_name=_brand_name(),
            key_data=key_data or [],
        )
        _record_rendered(self.recorder, "titles", prompt)
        self.recorder.used["titles"] = f"titles（{category or '全局'}）"
        try:
            titles = load_json_from_llm(self.llm.complete(
                {"task": "titles", "prompt": prompt, "temperature": 0.7, "expect_json": True})).get("titles", [])
        except Exception:
            # JSON 模式偶发被网关拒绝/返回坏 JSON 时，不带 response_format 重试一次
            logger.exception("Titles generation (json mode) failed, retrying without response_format")
            try:
                titles = load_json_from_llm(self.llm.complete(
                    {"task": "titles", "prompt": prompt, "temperature": 0.7})).get("titles", [])
            except Exception as e2:
                logger.exception("Titles generation fallback failed, using placeholder titles")
                self.recorder.warn(f"标题生成失败（{_short_err(e2)}），当前为占位标题，建议重新生成")
                titles = [{"text": f"模拟标题 {i}", "style": "通用", "score": 7.0}
                          for i in range(1, TITLE_CANDIDATE_COUNT + 1)]
        short_by = TITLE_CANDIDATE_COUNT - len(titles)
        while len(titles) < TITLE_CANDIDATE_COUNT:
            titles.append({"text": f"补充标题 {len(titles) + 1}", "style": "通用", "score": 6.0})
        if short_by > 0:
            self.recorder.warn(f"标题仅生成 {TITLE_CANDIDATE_COUNT - short_by} 个，已用占位补齐 {short_by} 个")
        return titles[:TITLE_CANDIDATE_COUNT]

    # ------------------------------------------------------------------
    # 去 AI 味：审查清单驱动的改写（灵感来自 avoid-ai-writing 的
    # 审查→改写→自查方法，清单在 prompts/deai_rules.j2，可自行编辑）
    # ------------------------------------------------------------------

    def deai(self, article_md: str) -> str:
        """对照 AI 味清单审查并改写正文；失败或输出为空时原样返回。"""
        prompt = render_prompt("deai", article=article_md, brand_name=_brand_name())
        _record_rendered(self.recorder, "deai", prompt)
        self.recorder.used["deai"] = "deai（全局）"
        try:
            revised = self.llm.complete({"task": "deai", "prompt": prompt, "temperature": 0.5, "max_tokens": ARTICLE_MAX_TOKENS})
        except Exception as e:
            logger.warning("De-AI pass failed, keeping original: %s", e)
            self.recorder.warn(f"去 AI 味润色失败（{_short_err(e)}），已保留原文")
            return article_md
        revised = (revised or "").strip()
        # 输出不可用（空/没有正文结构）时保底用原文
        if not revised or not revised.startswith("#"):
            logger.warning("De-AI pass returned unusable output, keeping original")
            return article_md
        return revised

    # ------------------------------------------------------------------
    # 忠实译模式
    # ------------------------------------------------------------------

    @staticmethod
    def split_faithful_chunks(text: str, max_chars: int = FAITHFUL_CHUNK_CHARS) -> list[str]:
        """按段落分组切到单次翻译调用的大小，保持句子连续。"""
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

    def faithful(self, parsed, is_cancelled, on_progress) -> list[dict]:
        """忠实译：逐段原样转成中文公众号文风，不改编、不拓展、不删减。"""
        chunks = self.split_faithful_chunks(parsed.plain_text)
        parts: list[dict] = []
        total = len(chunks)
        for i, chunk in enumerate(chunks, start=1):
            if is_cancelled():
                raise PipelineCancelled()
            if total > 1:
                on_progress(f"忠实翻译第 {i}/{total} 段")
            prompt = render_prompt("faithful", chunk=chunk)
            _record_rendered(self.recorder, f"faithful-{i}", prompt)
            try:
                content = self.llm.complete(
                    {"task": "faithful", "prompt": prompt, "temperature": 0.3, "max_tokens": FAITHFUL_MAX_TOKENS})
            except Exception as e:
                logger.warning("Faithful chunk %s failed: %s, falling back to raw text", i, e)
                content = chunk
            content = clean_section(content, "")
            if not content:
                content = chunk
            parts.append({"id": f"faithful-{i}", "title": f"正文 {i}", "content": content})
        logger.info("Faithful mode: %d chunks translated", len(parts))
        return parts

    # ------------------------------------------------------------------
    # 段落重写（任务完成后的编辑动作）
    # ------------------------------------------------------------------

    def rewrite(self, section_title: str, section_content: str, instruction: str,
                category: str) -> str:
        prompt = render_prompt(
            "rewrite",
            section_title=section_title, section_content=section_content,
            instruction=instruction, style_context="", brand_name=_brand_name(),
        )
        _record_rendered(self.recorder, "rewrite", prompt)
        self.recorder.used["rewrite"] = f"rewrite（{category or '全局'}）"
        try:
            return self.llm.complete({"task": "rewrite", "prompt": prompt, "temperature": 0.7})
        except Exception as e:
            return section_content + f"\n\n[改写失败: {e}]"


def clean_section(content: str, section_title: str) -> str:
    """规范模型输出：去掉重复的段落标题行与多余空行。"""
    content = content.strip()
    if not content:
        return content
    title_variants = {section_title, f"# {section_title}", f"## {section_title}", f"### {section_title}"}
    lines = content.splitlines()
    if lines and lines[0].strip() in title_variants:
        lines = lines[1:]
    kept: list[str] = []
    for ln in lines:
        if ln.strip() in title_variants:
            continue
        kept.append(ln.rstrip())
    return "\n".join(kept).strip()
