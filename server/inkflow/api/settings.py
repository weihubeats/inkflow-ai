"""设置 API：运行时配置（AI/抓取/生成三组）、模型目录、连通性测试、Prompt 模板编辑。"""
from fastapi import APIRouter

from inkflow.api.schemas import SavePromptRequest, SaveSettingsRequest, TestSettingsRequest
from inkflow.core.config import SETTING_GROUPS, SETTING_SPECS, env_default
from inkflow.services import ai_test
from inkflow.services.catalog import get_catalog
from inkflow.services.prompts import list_templates, read_template, save_template
from inkflow.services.runtime_config import clear_runtime_config, get_runtime_config, masked_view, set_runtime_config

router = APIRouter()


@router.get("/settings")
def get_settings():
    """生效配置（secret 掩码）+ 全部配置项元信息（前端表单据此渲染）。"""
    return {
        "config": masked_view(),
        "specs": [
            {
                "key": s.key,
                "label": s.label,
                "group": s.group,
                "type": s.type,
                "options": s.options,
                "placeholder": s.placeholder,
                "help": s.help,
                "default": env_default(s.key),
            }
            for s in SETTING_SPECS
        ],
        "groups": SETTING_GROUPS,
    }


@router.get("/settings/reveal/{key}")
def reveal_setting(key: str):
    """按需查看 secret 配置项的明文（本机单人工具，不做鉴权；仅 secret 键支持）。"""
    spec = next((s for s in SETTING_SPECS if s.key == key), None)
    if spec is None:
        raise ValueError(f"未知配置项：{key}")
    if spec.type != "secret":
        raise ValueError("仅 secret 配置项支持查看明文")
    return {"key": key, "value": get_runtime_config().get(key, "")}


@router.post("/settings")
def save_settings(body: SaveSettingsRequest):
    values = {
        k: str(v).strip()
        for k, v in body.config.items()
        if isinstance(v, str) or isinstance(v, int) or isinstance(v, float) or isinstance(v, bool)
    }
    # secret 留空 = 不修改（避免误清 Key）；普通键留空 = 清除覆盖回退 .env
    to_save: dict[str, str] = {}
    for key, value in values.items():
        spec = next((s for s in SETTING_SPECS if s.key == key), None)
        if spec is None:
            continue
        if spec.type == "secret" and value == "":
            continue
        to_save[key] = value
    set_runtime_config(to_save)
    return {"ok": True, "config": masked_view()}


@router.post("/settings/reset")
def reset_settings(group: str | None = None):
    cleared = clear_runtime_config(group=group)
    return {"ok": True, "cleared": cleared, "config": masked_view()}


@router.post("/settings/test")
def test_settings(body: TestSettingsRequest):
    return ai_test.test_connectivity(body.target, body.config)


@router.get("/settings/model-catalog")
def model_catalog():
    return get_catalog()


# ---------------------------------------------------------------------------
# Prompt 模板（直接读写 .j2 文件）
# ---------------------------------------------------------------------------

@router.get("/settings/prompts")
def list_prompts():
    return {"items": list_templates()}


@router.get("/settings/prompts/{name}")
def get_prompt(name: str, scope: str = ""):
    return {"name": name, "scope": scope, "content": read_template(name, scope)}


@router.put("/settings/prompts/{name}")
def update_prompt(name: str, body: SavePromptRequest, scope: str = ""):
    save_template(name, scope, body.content)
    return {"ok": True, "name": name, "scope": scope}
