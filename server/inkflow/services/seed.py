"""启动时的默认数据播种（幂等）。"""
import logging

from sqlmodel import select

from inkflow.db import get_session
from inkflow.models import StyleRule

logger = logging.getLogger(__name__)

# 首次启动时播种的默认风格规则
DEFAULT_STYLE_RULES: list[tuple[str, str]] = [
    ("文章开头要尽快进入主题，避免冗长铺垫。", "system"),
    ("标题尽量清晰、有信息量，避免低质震惊体。", "system"),
    ("段落保持短小，适合移动端阅读。", "system"),
    ("技术内容需要解释背景和价值，不要只堆砌术语。", "system"),
    ("结尾给出读者可执行建议或判断。", "system"),
]


def seed_defaults() -> None:
    session = get_session()
    try:
        existing = {r.rule for r in session.exec(select(StyleRule)).all()}
        added = 0
        for rule_text, source in DEFAULT_STYLE_RULES:
            if rule_text not in existing:
                session.add(StyleRule(rule=rule_text, weight=1.0, source=source))
                added += 1
        session.commit()
        if added:
            logger.info("Seeded %d default style rule(s)", added)
    finally:
        session.close()
