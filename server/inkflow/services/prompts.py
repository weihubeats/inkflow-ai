"""Prompt 模板的唯一解析入口。

v1 的 prompt 存在数据库表里、带 4 级级联（source_type×category）和版本管理 UI；
v2 改为纯文件管理：

* ``prompts/{name}.j2`` 全局默认
* ``prompts/{name}.{source_type}.j2`` 按来源类型覆盖（存在即生效）

模板可在设置页直接编辑（API 读写文件），Jinja 环境 auto_reload，改完即生效。
"""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, Template

from inkflow.core.config import BASE_DIR
from inkflow.core.constants import SOURCE_TYPES, source_type_label

PROMPTS_DIR = BASE_DIR / "inkflow" / "prompts"

# 模板名 -> 用途说明（API 列表用）
PROMPT_NAMES: dict[str, str] = {
    "understand": "理解素材：摘要/要点/关键数据/角度/分类",
    "outline": "生成大纲（创作模式）",
    "article": "整篇创作",
    "deai": "去 AI 味：审查并改写正文",
    "deai_rules": "去 AI 味：审查清单（被 deai.j2 引用）",
    "faithful": "忠实译：逐段转写",
    "titles": "标题候选",
    "rewrite": "段落重写",
    "classify": "语料分类",
    "style_rules": "反馈进化：从反馈沉淀规则",
    "style_import": "范文提炼：从范文提炼规则",
}

_env = Environment(
    loader=FileSystemLoader(str(PROMPTS_DIR)),
    trim_blocks=True,
    lstrip_blocks=True,
    auto_reload=True,
)


def _filename(name: str, scope: str) -> str:
    return f"{name}.{scope}.j2" if scope else f"{name}.j2"


def _validate(name: str, scope: str) -> None:
    if name not in PROMPT_NAMES:
        raise ValueError(f"未知的 prompt 模板：{name}")
    if scope and scope not in SOURCE_TYPES:
        raise ValueError(f"未知的来源类型：{scope}")


def resolve_template(name: str, scope: str | None = None) -> tuple[str, Template]:
    """返回 (label, template)。优先来源类型覆盖文件，其次全局文件。"""
    scope = scope or ""
    if scope and (PROMPTS_DIR / _filename(name, scope)).exists():
        return f"{name}（{source_type_label(scope)}覆盖）", _env.get_template(_filename(name, scope))
    return f"{name}（默认文件）", _env.get_template(_filename(name, ""))


def render(name: str, scope: str | None = None, **ctx) -> str:
    """按解析到的模板渲染 prompt。scope 为来源类型覆盖；模板变量走 **ctx。"""
    _, tpl = resolve_template(name, scope)
    return tpl.render(**ctx)


def list_templates() -> list[dict]:
    """全部模板及各 scope 的存在情况（API 用）。"""
    items = []
    for name, purpose in PROMPT_NAMES.items():
        scopes = {"": PROMPTS_DIR / f"{name}.j2"}
        for st in SOURCE_TYPES:
            p = PROMPTS_DIR / f"{name}.{st}.j2"
            if p.exists():
                scopes[st] = p
        items.append({
            "name": name,
            "purpose": purpose,
            "files": [
                {
                    "scope": scope,
                    "scope_label": source_type_label(scope) if scope else "全局",
                    "file_name": p.name,
                }
                for scope, p in scopes.items()
            ],
        })
    return items


def read_template(name: str, scope: str = "") -> str:
    _validate(name, scope)
    path = PROMPTS_DIR / _filename(name, scope)
    if not path.exists():
        raise ValueError(f"模板文件不存在：{path.name}")
    return path.read_text(encoding="utf-8")


def save_template(name: str, scope: str, content: str) -> None:
    """保存模板内容到 .j2 文件（设置页编辑用）。空内容不允许保存，防止误清。"""
    _validate(name, scope)
    if not (content or "").strip():
        raise ValueError("模板内容不能为空")
    path = PROMPTS_DIR / _filename(name, scope)
    backup = path.with_suffix(".j2.bak")
    if path.exists():
        backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.write_text(content, encoding="utf-8")
