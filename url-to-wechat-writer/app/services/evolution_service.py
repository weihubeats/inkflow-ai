import logging
from sqlmodel import select, col
from app.config import BASE_DIR
from app.database import get_session
from app.models import Feedback, StyleRule, EvolutionRun
from app.services.llm import get_llm_provider, load_json_from_llm

logger = logging.getLogger(__name__)

PROMPTS_DIR = str(BASE_DIR / "app" / "prompts")


def run_evolution(feedback_limit: int = 30) -> dict:
    session = get_session()
    llm = get_llm_provider()

    feedbacks = session.exec(
        select(Feedback).order_by(col(Feedback.id).desc()).limit(feedback_limit)
    ).all()

    positive_examples = [f for f in feedbacks if f.rating >= 8]
    negative_examples = [f for f in feedbacks if f.rating <= 5]
    comments = [f.comment for f in feedbacks if f.comment]

    from app.services.generator import _load_template
    try:
        tpl = _load_template("style_rules")
        prompt = tpl.render(
            positive_examples="\n".join(f"Rating: {f.rating}, Content: {_truncate(f.final_content, 300) if f.final_content else ''}" for f in positive_examples),
            negative_examples="\n".join(f"Rating: {f.rating}, Content: {_truncate(f.final_content, 300) if f.final_content else ''}" for f in negative_examples),
            comments="\n".join(comments[:20]),
        )
    except Exception:
        prompt = f"请从以下反馈中总结写作风格规则。正面案例: {len(positive_examples)} 条，负面案例: {len(negative_examples)} 条，评论: {' '.join(comments[:10])}"

    default_rules = [
        "文章开头要尽快进入主题，避免冗长铺垫。",
        "标题尽量清晰、有信息量，避免低质震惊体。",
        "段落保持短小，适合移动端阅读。",
        "技术内容需要解释背景和价值，不要只堆砌术语。",
        "结尾给出读者可执行建议或判断。",
        "少用 AI 腔（首先、其次、总之、值得注意的是、综上所述），写作口语化，像朋友聊天。",
        "句尾一律不加句号，标点不用太工整，保持自然说话的感觉。",
    ]

    try:
        response = llm.complete({"task": "style_rules", "prompt": prompt, "temperature": 0.7, "expect_json": True})
        data = load_json_from_llm(response)
        new_rules = data.get("rules", [])
    except Exception:
        logger.warning("Evolution LLM call failed, using default rules")
        new_rules = default_rules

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
            sr = StyleRule(rule=rule_text, weight=1.0, source="evolution")
            session.add(sr)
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
    session.close()

    return {"id": run_id, "feedback_count": len(feedbacks), "rules_added": added}


def _truncate(text: str, max_len: int) -> str:
    return text[:max_len] + "..." if len(text) > max_len else text
