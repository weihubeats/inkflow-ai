from pathlib import Path

from sqlmodel import select
from app.config import BASE_DIR
from app.database import get_session
from app.models import StyleRule, PromptTemplate

PROMPTS_DIR = BASE_DIR / "app" / "prompts"
PROMPT_NAMES = ["understand", "outline", "article", "section", "titles", "rewrite", "style_rules", "classify", "style_import"]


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

    # Seed source_type='github' dimension for outline/section/article: only for
    # GitHub sources, so GitHub 链接的文章能用到专属的提示词。
    # 没有启用的 github 模板时才创建。
    for name in ("outline", "section", "article"):
        file_path = PROMPTS_DIR / f"{name}.j2"
        if not file_path.exists():
            continue
        active_gh = session.exec(
            select(PromptTemplate).where(
                PromptTemplate.name == name,
                PromptTemplate.source_type == "github",
                PromptTemplate.active == True,
            )
        ).first()
        if active_gh:
            continue
        others = session.exec(
            select(PromptTemplate).where(PromptTemplate.name == name)
        ).all()
        same_dim = [t for t in others if (t.source_type or None) == "github" and (t.category or None) == ""]
        version = max((t.version for t in same_dim), default=0) + 1
        session.add(PromptTemplate(
            name=name,
            version=version,
            content=file_path.read_text(encoding="utf-8"),
            active=True,
            source_type="github",
        ))
        for t in same_dim:
            t.active = False
            session.add(t)

    session.commit()
    print(f"Seeded {len(defaults)} style rules, {len(PROMPT_NAMES)} prompt templates")


def main():
    seed()


if __name__ == "__main__":
    main()
