"""风格进化：从最近的反馈里沉淀新的风格规则。"""
import logging

from sqlmodel import col, select

from inkflow.core.utils import truncate
from inkflow.db import get_session
from inkflow.models import EvolutionRun, Feedback, StyleRule
from inkflow.services.llm import get_llm_provider, load_json_from_llm
from inkflow.services.prompts import render as render_prompt

logger = logging.getLogger(__name__)

# LLM 调用失败时的兜底规则（与 seed 的默认规则一致）
_FALLBACK_RULES = [
    "文章开头要尽快进入主题，避免冗长铺垫。",
    "标题尽量清晰、有信息量，避免低质震惊体。",
    "段落保持短小，适合移动端阅读。",
    "技术内容需要解释背景和价值，不要只堆砌术语。",
    "结尾给出读者可执行建议或判断。",
    "少用 AI 腔（首先、其次、总之、值得注意的是、综上所述），写作口语化，像朋友聊天。",
    "句尾一律不加句号，标点不用太工整，保持自然说话的感觉。",
]


def run_evolution(feedback_limit: int = 30) -> dict:
    session = get_session()
    try:
        llm = get_llm_provider()

        feedbacks = session.exec(
            select(Feedback).order_by(col(Feedback.id).desc()).limit(feedback_limit)
        ).all()

        positive = [f for f in feedbacks if f.rating >= 8]
        negative = [f for f in feedbacks if f.rating <= 5]
        comments = [f.comment for f in feedbacks if f.comment]

        prompt = render_prompt(
            "style_rules",
            positive_examples="\n".join(
                f"Rating: {f.rating}, Content: {truncate(f.final_content, 300) if f.final_content else ''}"
                for f in positive),
            negative_examples="\n".join(
                f"Rating: {f.rating}, Content: {truncate(f.final_content, 300) if f.final_content else ''}"
                for f in negative),
            comments="\n".join(comments[:20]),
        )

        try:
            response = llm.complete({"task": "style_rules", "prompt": prompt, "temperature": 0.7, "expect_json": True})
            new_rules = load_json_from_llm(response).get("rules", [])
        except Exception:
            logger.warning("Evolution LLM call failed, using fallback rules")
            new_rules = _FALLBACK_RULES

        existing_rules = {r.rule.lower() for r in session.exec(select(StyleRule)).all()}
        added = []
        for rule_text in new_rules:
            rule_key = rule_text.lower()
            if rule_key in existing_rules:
                existing = session.exec(select(StyleRule).where(col(StyleRule.rule).ilike(rule_text))).first()
                if existing:
                    existing.weight += 0.5
                    session.add(existing)
            else:
                session.add(StyleRule(rule=rule_text, weight=1.0, source="evolution"))
                added.append(rule_text)
                existing_rules.add(rule_key)

        run = EvolutionRun(
            summary=f"新增 {len(added)} 条风格规则，共处理 {len(feedbacks)} 条反馈",
            rules_added_json=added,
            feedback_count=len(feedbacks),
        )
        session.add(run)
        session.commit()
        run_id = int(run.id)
        feedback_count = len(feedbacks)
    finally:
        session.close()

    return {"id": run_id, "feedback_count": feedback_count, "rules_added": added}


def list_runs(limit: int = 20, offset: int = 0) -> list[EvolutionRun]:
    session = get_session()
    try:
        return session.exec(
            select(EvolutionRun).order_by(col(EvolutionRun.id).desc()).offset(offset).limit(limit)
        ).all()
    finally:
        session.close()


def count_runs() -> int:
    session = get_session()
    try:
        return len(session.exec(select(EvolutionRun)).all())
    finally:
        session.close()
