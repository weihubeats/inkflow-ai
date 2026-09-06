"""AI 服务商与模型预设目录（数据文件 ``inkflow/model_catalog.json``）。

AI 配置页的「服务商预设」下拉、Base URL / 模型名建议、以及按 base_url 匹配的
重试 profile 全部由该目录驱动。接口实时读文件，编辑 JSON 刷新页面即生效。
"""
import json

from inkflow.core.config import BASE_DIR
from inkflow.services.llm.base import ProviderProfile

CATALOG_PATH = BASE_DIR / "inkflow" / "model_catalog.json"


def get_catalog() -> dict:
    """读取模型目录；文件缺失或损坏时返回空目录而不是让页面报错。"""
    try:
        with open(CATALOG_PATH, encoding="utf-8") as f:
            catalog = json.load(f)
    except (OSError, ValueError):
        return {"providers": []}
    if not isinstance(catalog.get("providers"), list):
        return {"providers": []}
    return catalog


def find_provider(key: str) -> dict | None:
    for p in get_catalog()["providers"]:
        if p.get("key") == key:
            return p
    return None


def profile_for_base_url(base_url: str) -> ProviderProfile:
    """按配置的 base_url 匹配目录条目，取出重试 profile；未命中给默认值。

    base_urls 条目形如 ``{"url": ..., "note": ..., "profile": {...}}``，
    例如 SenseNova 的 token 网关声明了 ``disable_thinking_on_retry``。
    """
    normalized = (base_url or "").rstrip("/")
    for provider in get_catalog()["providers"]:
        for entry in provider.get("base_urls", []):
            url = (entry.get("url") or "").rstrip("/")
            if url and url == normalized:
                raw = entry.get("profile") or {}
                return ProviderProfile(
                    disable_thinking_on_retry=bool(raw.get("disable_thinking_on_retry", False)),
                    retry_max_tokens_scale=float(raw.get("retry_max_tokens_scale", 1.0)),
                    max_tokens_cap=raw.get("max_tokens_cap"),
                )
    return ProviderProfile()
