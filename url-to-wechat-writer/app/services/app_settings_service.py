"""运行时应用配置（app_settings 表）的读写。

AI 相关配置（LLM/Embedding 的 provider、base_url、api_key、model、超时重试等）
保存到数据库后立即生效，无需重启服务；数据库没有的键回退到 .env 默认值。
"""
import sqlmodel
from sqlmodel import select

from app.config import settings
from app.database import get_session
from app.models import AppSetting

# 可在 AI 配置页编辑的全部配置项及其元信息（label/类型/默认值来源 settings.<KEY>）
AI_SETTING_KEYS: dict[str, dict] = {
    "LLM_PROVIDER": {"label": "LLM Provider", "type": "select", "options": ["mock", "openai"]},
    "LLM_BASE_URL": {"label": "LLM Base URL", "type": "text", "placeholder": "https://api.openai.com/v1"},
    "LLM_API_KEY": {"label": "LLM API Key", "type": "secret"},
    "LLM_MODEL": {"label": "LLM 模型名", "type": "text", "placeholder": "gpt-4o-mini / deepseek-chat / glm-4-flash ..."},
    "LLM_MAX_TOKENS": {"label": "单次生成 max_tokens", "type": "int", "default": 4000},
    "LLM_TIMEOUT": {"label": "请求超时（秒）", "type": "int", "default": 300},
    "LLM_RETRY_ATTEMPTS": {"label": "失败重试次数", "type": "int", "default": 3},
    "LLM_RETRY_BACKOFF": {"label": "重试退避基数（秒）", "type": "float", "default": 1.0},
    "EMBEDDING_PROVIDER": {"label": "Embedding Provider", "type": "select", "options": ["mock", "openai"]},
    "EMBEDDING_BASE_URL": {"label": "Embedding Base URL", "type": "text", "placeholder": "https://api.openai.com/v1"},
    "EMBEDDING_API_KEY": {"label": "Embedding API Key", "type": "secret"},
    "EMBEDDING_MODEL": {"label": "Embedding 模型名", "type": "text", "placeholder": "text-embedding-3-small ..."},
}


def get_setting(key: str) -> str | None:
    """读单个配置项的数据库覆盖值；无覆盖返回 None。"""
    session = get_session()
    try:
        row = session.get(AppSetting, key)
        return row.value if row else None
    finally:
        session.close()


def set_settings(values: dict[str, str]) -> None:
    """批量保存配置覆盖（空字符串表示清除覆盖，回退到 .env 默认值）。"""
    from app.utils import utcnow

    session = get_session()
    try:
        for key, value in values.items():
            if key not in AI_SETTING_KEYS:
                continue
            row = session.get(AppSetting, key)
            if value == "":
                if row is not None:
                    session.delete(row)
                continue
            if row is None:
                row = AppSetting(key=key, value=value)
            else:
                row.value = value
            row.updated_at = utcnow()
            session.add(row)
        session.commit()
    finally:
        session.close()


def clear_ai_settings() -> int:
    """清除全部 AI 配置覆盖，恢复 .env 默认值。返回清除的条数。"""
    session = get_session()
    try:
        rows = session.exec(select(AppSetting).where(sqlmodel.col(AppSetting.key).in_(list(AI_SETTING_KEYS)))).all()
        for row in rows:
            session.delete(row)
        session.commit()
        return len(rows)
    finally:
        session.close()


def get_ai_config() -> dict[str, str]:
    """当前生效的 AI 配置：数据库覆盖值优先，否则回退到 settings（.env）。

    值统一转成字符串；secret 键原样返回，仅在 API 展示层做掩码。
    """
    session = get_session()
    try:
        rows = session.exec(select(AppSetting)).all()
        overrides = {r.key: r.value for r in rows if r.key in AI_SETTING_KEYS}
    finally:
        session.close()

    config = {}
    for key in AI_SETTING_KEYS:
        if key in overrides and overrides[key] != "":
            config[key] = overrides[key]
            continue
        config[key] = _default_for(key)
    return config


def get_provider_config(provider: str) -> dict[str, str]:
    """按前缀取某一组配置（provider='LLM' / 'EMBEDDING'），键名去掉前缀。"""
    config = get_ai_config()
    prefix = f"{provider}_"
    return {k[len(prefix):]: v for k, v in config.items() if k.startswith(prefix)}


def _default_for(key: str) -> str:
    meta = AI_SETTING_KEYS[key]
    if hasattr(settings, key):
        return str(getattr(settings, key))
    return str(meta.get("default", ""))


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}****{value[-4:]}"
