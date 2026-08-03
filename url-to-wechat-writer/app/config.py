import os
from pydantic_settings import BaseSettings
from pathlib import Path

# url-to-wechat-writer 项目根目录（app/config.py 所在目录的上一级）
BASE_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    APP_ENV: str = "dev"
    DATA_DIR: Path = BASE_DIR / "data"
    DATABASE_URL: str = f"sqlite:///{BASE_DIR / 'data' / 'app.db'}"
    VECTOR_STORE_PATH: Path = BASE_DIR / "data" / "vector_store.jsonl"

    LLM_PROVIDER: str = "mock"
    LLM_MODEL: str = "mock-model"
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""

    EMBEDDING_PROVIDER: str = "mock"
    EMBEDDING_MODEL: str = "mock-embedding"
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_API_KEY: str = ""

    GITHUB_TOKEN: str = ""
    REQUEST_TIMEOUT: int = 20
    MAX_FETCH_BYTES: int = 5_000_000
    IMAGE_DIR: Path = BASE_DIR / "data" / "images"
    # 生成文章导出目录（生成完成后自动写 Markdown 到该目录，配图复制到其 images/ 子目录）
    ARTICLE_OUTPUT_DIR: Path = BASE_DIR.parent / "wechat-tech-articles"
    MAX_IMAGES_PER_ARTICLE: int = 20
    MAX_IMAGE_BYTES: int = 5_000_000
    READER_API_BASE_URL: str = "https://r.jina.ai"
    READER_API_KEY: str = ""
    # 过滤风格规则中逼模型编造数据/权威来源的规则（如"必须包含具体数据""倍数差""引入权威数据"），避免和"忠于素材"冲突
    STYLE_RULE_FABRICATION_FILTER: bool = True

    # 公众号署名：生成文章末尾统一署名，替换掉模型随手编的"© 2024 技术博主"之类
    WECHAT_ACCOUNT_NAME: str = "小奏技术"
    # 支持 {account} 占位符，会自动替换成 WECHAT_ACCOUNT_NAME
    WECHAT_FOOTER: str = "本文由「{account}」整理转发，仅供技术学习参考。"

    # GitHub 热门仓库收集：每日抓取数量上限
    TRENDING_DAILY_LIMIT: int = 25

    QUEUE_WORKERS: int = 2
    JOB_STALE_TIMEOUT: int = 1800
    LLM_TIMEOUT: int = 300
    LLM_RETRY_ATTEMPTS: int = 3
    LLM_RETRY_BACKOFF: float = 1.0

    model_config = {"env_prefix": "", "env_file": BASE_DIR / ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    @property
    def vector_store_path(self) -> Path:
        p = self.VECTOR_STORE_PATH
        return p if isinstance(p, Path) else Path(str(p))

    def ensure_paths(self) -> None:
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.vector_store_path.parent.mkdir(parents=True, exist_ok=True)
        img = self.IMAGE_DIR
        if isinstance(img, Path):
            img.mkdir(parents=True, exist_ok=True)
        out = self.ARTICLE_OUTPUT_DIR
        if isinstance(out, Path):
            out.mkdir(parents=True, exist_ok=True)

settings = Settings()

def ensure_dirs() -> None:
    settings.ensure_paths()
