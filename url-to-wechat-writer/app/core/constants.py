"""全应用共享常量的唯一来源。

文章分类、任务步骤、来源类型等曾经散落在 generator.py / style_service.py /
多个模板 / 前端 JS 里各自维护（最多 6 处副本），现在只允许这里定义一份，
前端通过 ``GET /api/v1/meta`` 获取，后端一律从本模块导入。
"""

# ---------------------------------------------------------------------------
# 文章分类
# ---------------------------------------------------------------------------

# key -> （中文标签，给 LLM 的分类说明）
ARTICLE_CATEGORIES: dict[str, tuple[str, str]] = {
    "github_repo": (
        "GitHub 仓库推荐",
        "推荐开源项目、工具、库，突出功能亮点与使用价值",
    ),
    "tech_share": (
        "技术分享",
        "讲解技术知识、语言特性、框架原理",
    ),
    "practical_tips": (
        "实战排坑",
        "踩坑记录、调试实战、操作教程",
    ),
    "security": (
        "安全预警",
        "漏洞披露、安全风险、供应链攻击",
    ),
    "hot_news": (
        "热点资讯",
        "行业动态、工具评测、观点评论、职场话题",
    ),
}


def category_label(category: str | None) -> str:
    if not category:
        return "全局"
    return ARTICLE_CATEGORIES.get(category, (category, ""))[0]


def category_description(category: str) -> str:
    return ARTICLE_CATEGORIES.get(category, ("", ""))[1]


# ---------------------------------------------------------------------------
# 来源类型
# ---------------------------------------------------------------------------

SOURCE_TYPES: dict[str, str] = {
    "github": "GitHub 链接",
    "blog": "博客文章",
    "twitter": "Twitter/X",
}


def source_type_label(source_type: str | None) -> str:
    if not source_type:
        return "全局"
    return SOURCE_TYPES.get(source_type, source_type)


# ---------------------------------------------------------------------------
# 生成模式
# ---------------------------------------------------------------------------

GENERATION_MODES: dict[str, str] = {
    "creative": "创作：理解素材后按公众号风格重新创作",
    "faithful": "忠实译：逐段忠实转成中文，不改编不删减",
}

# ---------------------------------------------------------------------------
# 任务处理步骤（进度条的唯一来源，前端从 /api/v1/meta 读取）
# ---------------------------------------------------------------------------

# (key, 中文标签, 完成该步骤时的进度百分比)
JOB_STEPS: list[tuple[str, str, int]] = [
    ("queued", "排队等待", 0),
    ("fetching", "正在抓取文章", 15),
    ("parsing", "正在解析文章", 22),
    ("images", "正在下载图片", 30),
    ("understanding", "正在理解文章", 35),
    ("outlining", "正在生成大纲", 50),
    ("writing", "正在生成正文", 65),
    ("rewriting", "正在重写段落", 68),
    ("polishing", "正在去 AI 味润色", 78),
    ("titling", "正在生成标题", 85),
    ("assembling", "正在组装文章", 93),
    ("done", "已完成", 100),
    ("failed", "处理失败", 100),
]

STEP_LABELS: dict[str, str] = {key: label for key, label, _ in JOB_STEPS}
STEP_PCTS: dict[str, int] = {key: pct for key, _, pct in JOB_STEPS}

# ---------------------------------------------------------------------------
# 生成参数上限
# ---------------------------------------------------------------------------

# 理解 / 大纲 / 写作阶段喂给 LLM 的素材截断长度
UNDERSTAND_CONTENT_CHARS = 8000
OUTLINE_SOURCE_CHARS = 6000
ARTICLE_SOURCE_CHARS = 15000
# 忠实译模式每个分段的最大字符数
FAITHFUL_CHUNK_CHARS = 2200
# 标题候选固定生成数量
TITLE_CANDIDATE_COUNT = 10
# 忠实译分段 / 整篇生成的 max_tokens
FAITHFUL_MAX_TOKENS = 8000
ARTICLE_MAX_TOKENS = 8000
