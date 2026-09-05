"""AI 服务商与模型预设目录（通用配置）。

数据来自 ``app/model_catalog.json``，AI 配置页的「服务商预设」下拉、
Base URL / 模型名建议列表全部由该目录驱动。每次调用都重新读文件
（文件很小），编辑 JSON 保存后页面刷新即可生效，无需重启服务、无需改代码。
"""
import json

from app.config import BASE_DIR

CATALOG_PATH = BASE_DIR / "app" / "model_catalog.json"


def get_catalog() -> dict:
    """读取模型目录 JSON；文件缺失或损坏时返回空目录而不是让页面报错。"""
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
