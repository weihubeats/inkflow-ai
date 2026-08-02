from pathlib import Path

from sqlmodel import select
from app.database import get_session
from app.models import StyleRule, PromptTemplate

PROMPTS_DIR = Path("app/prompts")
PROMPT_NAMES = ["understand", "outline", "section", "titles", "rewrite", "style_rules", "classify", "style_import"]


def seed():
    session = get_session()
    # Seed default style rules
    existing_rules = {r.rule.lower() for r in session.exec(select(StyleRule)).all()}
    defaults = [
        ("文章开头要尽快进入主题，避免冗长铺垫。", "system"),
        ("标题尽量清晰、有信息量，避免低质震惊体。", "system"),
        ("段落保持短小，适合移动端阅读。", "system"),
        ("技术内容需要解释背景和价值，不要只堆砌术语。", "system"),
        ("结尾给出读者可执行建议或判断。", "system"),
    ]
    for rule_text, source in defaults:
        if rule_text.lower() not in existing_rules:
            session.add(StyleRule(rule=rule_text, weight=1.0, source=source))
            existing_rules.add(rule_text.lower())

    # Seed prompt templates from the default .j2 files (DB takes precedence later)
    existing_names = {t.name for t in session.exec(select(PromptTemplate)).all()}
    for name in PROMPT_NAMES:
        if name in existing_names:
            continue
        file_path = PROMPTS_DIR / f"{name}.j2"
        if file_path.exists():
            session.add(PromptTemplate(
                name=name,
                version=1,
                content=file_path.read_text(encoding="utf-8"),
                active=True,
            ))
            existing_names.add(name)

    session.commit()
    print(f"Seeded {len(defaults)} style rules, {len(PROMPT_NAMES)} prompt templates")


def main():
    seed()


if __name__ == "__main__":
    main()
