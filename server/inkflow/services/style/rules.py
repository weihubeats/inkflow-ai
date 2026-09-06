"""风格规则：CRUD、编造类规则过滤、生成用风格上下文拼装。"""
from sqlmodel import select

from inkflow.core.constants import ARTICLE_CATEGORIES, category_description
from inkflow.db import get_session
from inkflow.models import StyleRule
from inkflow.services.runtime_config import get_runtime_config_typed

# 会逼模型编造素材里没有的数据/权威来源/互动套话的风格规则片段。
# 这些规则和"忠于素材"直接冲突，构建风格上下文时默认过滤掉
# （可用运行时配置 STYLE_RULE_FABRICATION_FILTER 关闭过滤）。
_FABRICATION_RULE_FRAGMENTS = (
    "必须包含具体数据",
    "出现具体数据",
    "必须引入",
    "引入第三方权威",
    "第三方权威",
    "三段式",
    "对比值",
    "倍数差",
    "必须设问",
    "设问句",
    "互动问题",
    "互动提问",
    "版权信息",
    "强烈冲突",
    "数据呈现",
    "现象→数据",
    "数据对比必须",
)


def list_rules(category: str | None = None, enabled_only: bool = False) -> list[StyleRule]:
    session = get_session()
    try:
        query = select(StyleRule).order_by(StyleRule.weight.desc())
        if enabled_only:
            query = query.where(StyleRule.enabled == True)  # noqa: E712
        rules = session.exec(query).all()
    finally:
        session.close()
    if category:
        rules = [r for r in rules if not r.category or r.category == category]
    return rules


def add_rule(rule: str, weight: float = 1.0, category: str | None = None, source: str = "manual") -> StyleRule:
    rule = (rule or "").strip()
    if not rule:
        raise ValueError("规则内容不能为空")
    if category and category not in ARTICLE_CATEGORIES:
        raise ValueError(f"未知分类：{category}")
    session = get_session()
    try:
        row = StyleRule(rule=rule, weight=weight, category=category or None, source=source)
        session.add(row)
        session.commit()
        session.refresh(row)
        return row
    finally:
        session.close()


def update_rule(rule_id: int, *, enabled: bool | None = None, rule: str | None = None,
                weight: float | None = None) -> StyleRule:
    session = get_session()
    try:
        row = session.get(StyleRule, rule_id)
        if not row:
            raise ValueError(f"风格规则 {rule_id} 不存在")
        if enabled is not None:
            row.enabled = enabled
        if rule is not None and rule.strip():
            row.rule = rule.strip()
        if weight is not None:
            row.weight = weight
        session.add(row)
        session.commit()
        session.refresh(row)
        return row
    finally:
        session.close()


def delete_rule(rule_id: int) -> None:
    session = get_session()
    try:
        row = session.get(StyleRule, rule_id)
        if not row:
            raise ValueError(f"风格规则 {rule_id} 不存在")
        session.delete(row)
        session.commit()
    finally:
        session.close()


def get_enabled_style_rules(category: str | None = None) -> list[StyleRule]:
    """生效的风格规则：按分类匹配，并默认过滤逼模型编造数据的规则。"""
    rules = list_rules(category=category, enabled_only=True)
    if category is None:
        rules = [r for r in rules if not r.category]
    cfg = get_runtime_config_typed("generate")
    if cfg["STYLE_RULE_FABRICATION_FILTER"]:
        rules = [r for r in rules if not any(frag in r.rule for frag in _FABRICATION_RULE_FRAGMENTS)]
    return rules


def build_style_context(query: str, category: str | None = None) -> str:
    """把分类说明 + 生效规则 + 语料库相似片段拼成给 LLM 的风格上下文。"""
    from inkflow.services.style.corpus import StyleService

    rules = get_enabled_style_rules(category)
    examples = StyleService().search_style_examples(query, k=5, category=category)

    parts = []
    if category and category in ARTICLE_CATEGORIES:
        parts.append(f"【目标文章类型】{category}：{category_description(category)}")
        parts.append("")

    if rules:
        parts.append("【用户写作规则】")
        for i, rule in enumerate(rules, 1):
            parts.append(f"{i}. {rule.rule}")
        parts.append("")

    if examples:
        parts.append("【可参考历史文章片段】")
        for i, ex in enumerate(examples, 1):
            parts.append(f"片段 {i}：")
            parts.append(ex["text"][:300])
            parts.append("")

    return "\n".join(parts) if parts else ""
