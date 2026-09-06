"""应用配置：唯一注册表。

分两层：

* :class:`Settings` —— 进程级配置，只在启动时读取一次（数据库路径、静态目录、
  线程数等），同时为所有「运行时可编辑配置」声明 .env 默认值。
* :data:`SETTING_SPECS` —— 运行时可编辑配置的元信息注册表（AI、抓取、生成三组）。
  数据库 ``app_settings`` 表可以覆盖这些键（保存即生效，无需重启），
  没有覆盖的键回退到 Settings 的 .env 默认值。合并逻辑在
  ``inkflow/services/runtime_config.py``，本模块只放定义，保持无 DB 依赖。
"""
from dataclasses import dataclass, field
from pathlib import Path

from pydantic_settings import BaseSettings

# 服务端根目录（server/，即 inkflow/core/config.py 上两级）
BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # --- 进程级（不支持运行时修改） ---
    APP_ENV: str = "dev"
    DATA_DIR: Path = BASE_DIR / "data"
    DATABASE_URL: str = f"sqlite:///{BASE_DIR / 'data' / 'app.db'}"
    VECTOR_STORE_PATH: Path = BASE_DIR / "data" / "vector_store.jsonl"
    IMAGE_DIR: Path = BASE_DIR / "data" / "images"
    QUEUE_WORKERS: int = 2
    JOB_STALE_TIMEOUT: int = 1800

    # --- 运行时可编辑配置的 .env 默认值（键名与 SETTING_SPECS 一一对应） ---
    LLM_PROVIDER: str = "mock"
    LLM_MODEL: str = "mock-model"
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MAX_TOKENS: int = 4000
    LLM_TIMEOUT: int = 300
    LLM_RETRY_ATTEMPTS: int = 3
    LLM_RETRY_BACKOFF: float = 1.0

    EMBEDDING_PROVIDER: str = "mock"
    EMBEDDING_MODEL: str = "mock-embedding"
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_API_KEY: str = ""

    GITHUB_TOKEN: str = ""
    REQUEST_TIMEOUT: int = 20
    MAX_FETCH_BYTES: int = 5_000_000
    READER_API_BASE_URL: str = "https://r.jina.ai"
    READER_API_KEY: str = ""
    # GitHub 热门仓库收集：每日抓取数量上限
    TRENDING_DAILY_LIMIT: int = 25

    MAX_IMAGES_PER_ARTICLE: int = 20
    MAX_IMAGE_BYTES: int = 5_000_000
    # AI 媒体库单视频大小上限（图片沿用 MAX_IMAGE_BYTES）
    MAX_VIDEO_BYTES: int = 200_000_000
    # 过滤风格规则中逼模型编造数据/权威来源的规则，避免和"忠于素材"冲突
    STYLE_RULE_FABRICATION_FILTER: bool = True
    # 创作模式生成完正文后，自动跑一遍「去 AI 味」审查改写（deai.j2）
    DEAI_PASS: bool = True
    # 公众号署名：生成文章末尾统一署名，替换掉模型随手编的"© 2024 技术博主"之类
    WECHAT_ACCOUNT_NAME: str = "小奏技术"
    # 公众号排版品牌主题色（标题竖条/加粗强调/序号/链接等）
    WECHAT_THEME_COLOR: str = "#6366f1"
    # 支持 {account} 占位符，会自动替换成 WECHAT_ACCOUNT_NAME
    WECHAT_FOOTER: str = "本文由「{account}」整理转发，仅供技术学习参考。"
    # 生成文章导出目录（生成完成后自动写 Markdown 到该目录，配图复制到其 images/ 子目录）
    ARTICLE_OUTPUT_DIR: Path = BASE_DIR.parent / "data/articles"

    model_config = {"env_prefix": "", "env_file": BASE_DIR / ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    def ensure_paths(self) -> None:
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.VECTOR_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        out = self.ARTICLE_OUTPUT_DIR
        if isinstance(out, Path):
            out.mkdir(parents=True, exist_ok=True)


settings = Settings()


@dataclass
class SettingSpec:
    """单个运行时可编辑配置项的元信息（驱动后端校验与前端表单渲染）。"""

    key: str
    label: str
    group: str  # "ai" | "fetch" | "generate"
    type: str = "str"  # str | int | float | bool | secret | select | path
    default: str = ""
    options: list[str] = field(default_factory=list)
    placeholder: str = ""
    help: str = ""


SETTING_SPECS: list[SettingSpec] = [
    # --- AI ---
    SettingSpec("LLM_PROVIDER", "LLM Provider", "ai", "select", options=["mock", "openai"],
                help="openai 表示任意 OpenAI 兼容接口（DeepSeek/智谱/SenseNova 等）"),
    SettingSpec("LLM_BASE_URL", "LLM Base URL", "ai", placeholder="https://api.openai.com/v1"),
    SettingSpec("LLM_API_KEY", "LLM API Key", "ai", "secret"),
    SettingSpec("LLM_MODEL", "LLM 模型名", "ai", placeholder="gpt-4o-mini / deepseek-chat / glm-4-flash"),
    SettingSpec("LLM_MAX_TOKENS", "单次生成 max_tokens", "ai", "int", default="4000"),
    SettingSpec("LLM_TIMEOUT", "请求超时（秒）", "ai", "int", default="300"),
    SettingSpec("LLM_RETRY_ATTEMPTS", "失败重试次数", "ai", "int", default="3"),
    SettingSpec("LLM_RETRY_BACKOFF", "重试退避基数（秒）", "ai", "float", default="1.0"),
    SettingSpec("EMBEDDING_PROVIDER", "Embedding Provider", "ai", "select", options=["mock", "openai"]),
    SettingSpec("EMBEDDING_BASE_URL", "Embedding Base URL", "ai", placeholder="https://api.openai.com/v1"),
    SettingSpec("EMBEDDING_API_KEY", "Embedding API Key", "ai", "secret"),
    SettingSpec("EMBEDDING_MODEL", "Embedding 模型名", "ai", placeholder="text-embedding-3-small"),
    # --- 抓取 ---
    SettingSpec("GITHUB_TOKEN", "GitHub Token", "fetch", "secret",
                help="提高 GitHub API 限额，抓 issue/release/README 更稳"),
    SettingSpec("REQUEST_TIMEOUT", "抓取超时（秒）", "fetch", "int", default="20"),
    SettingSpec("MAX_FETCH_BYTES", "单页最大字节数", "fetch", "int", default="5000000"),
    SettingSpec("READER_API_BASE_URL", "Reader API 地址", "fetch", default="https://r.jina.ai",
                help="抓取降级链第三层：任意 URL 转干净正文"),
    SettingSpec("READER_API_KEY", "Reader API Key", "fetch", "secret"),
    SettingSpec("TRENDING_DAILY_LIMIT", "热点每日收集上限", "fetch", "int", default="25"),
    # --- 生成 / 品牌 ---
    SettingSpec("MAX_IMAGES_PER_ARTICLE", "单篇最多配图数", "generate", "int", default="20"),
    SettingSpec("MAX_IMAGE_BYTES", "单张图片最大字节数", "generate", "int", default="5000000"),
    SettingSpec("STYLE_RULE_FABRICATION_FILTER", "过滤编造型风格规则", "generate", "bool", default="true",
                help="过滤掉逼模型编造数据/权威来源的风格规则"),
    SettingSpec("DEAI_PASS", "生成后自动去 AI 味", "generate", "bool", default="true",
                help="创作模式正文写完自动对照 AI 味清单审查改写（忠实译模式不适用）"),
    SettingSpec("WECHAT_ACCOUNT_NAME", "公众号署名", "generate", default="小奏技术"),
    SettingSpec("WECHAT_THEME_COLOR", "排版主题色", "generate", default="#6366f1",
                help="公众号排版品牌色：标题竖条、加粗强调、序号、链接等"),
    SettingSpec("WECHAT_FOOTER", "文章页脚", "generate",
                default="本文由「{account}」整理转发，仅供技术学习参考。",
                help="支持 {account} 占位符"),
    SettingSpec("ARTICLE_OUTPUT_DIR", "文章导出目录", "generate", "path",
                default=str(BASE_DIR.parent / "data/articles"),
                help="生成完成后自动把 Markdown 写入该目录"),
]

SETTING_GROUPS: dict[str, str] = {
    "ai": "AI 服务",
    "fetch": "抓取",
    "generate": "生成与品牌",
}

_SPEC_BY_KEY: dict[str, SettingSpec] = {s.key: s for s in SETTING_SPECS}


def setting_spec(key: str) -> SettingSpec | None:
    return _SPEC_BY_KEY.get(key)


def env_default(key: str) -> str:
    """运行时配置的 .env 默认值（来自 Settings 字段）。"""
    value = getattr(settings, key, None)
    if value is None:
        spec = _SPEC_BY_KEY.get(key)
        return spec.default if spec else ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}****{value[-4:]}"
