from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from jinja2 import Environment, FileSystemLoader
from sqlmodel import Session

from app.api.deps import get_db
from app.config import BASE_DIR
from app.services.app_settings_service import (
    AI_SETTING_KEYS,
    clear_ai_settings,
    get_ai_config,
    mask_secret,
    set_settings,
)
from app.services.model_catalog import get_catalog

router = APIRouter()

_templates = Environment(loader=FileSystemLoader(BASE_DIR / "app" / "templates"), autoescape=True)


def _mask_config(config: dict[str, str]) -> dict:
    """展口配置给前端：API Key 只回掩码，不回传明文。"""
    result = {}
    for key in AI_SETTING_KEYS:
        value = config.get(key, "")
        if AI_SETTING_KEYS[key]["type"] == "secret":
            result[key] = {"masked": mask_secret(value), "configured": bool(value)}
        else:
            result[key] = value
    return result


@router.get("/settings/ai", response_class=HTMLResponse)
def ai_config_page(request: Request, session: Session = Depends(get_db)):
    config = get_ai_config()
    return _templates.get_template("ai_config.html").render(
        request=request,
        config=_mask_config(config),
        keys_meta=AI_SETTING_KEYS,
        catalog=get_catalog(),
    )


@router.get("/api/model-catalog")
def model_catalog_api():
    """AI 服务商与模型预设目录（数据文件 app/model_catalog.json，可自行编辑扩展）。"""
    return get_catalog()


@router.get("/api/ai-config")
def get_ai_config_api():
    return {"ok": True, "config": _mask_config(get_ai_config())}


@router.post("/api/ai-config")
async def save_ai_config_api(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "请求体必须是 JSON"}, status_code=400)

    values = body.get("config") if isinstance(body, dict) else None
    if not isinstance(values, dict):
        return JSONResponse({"ok": False, "error": "缺少 config 字段"}, status_code=400)

    # 空值语义：普通项空字符串=清除覆盖回退 .env；secret 项空=不修改（避免误清 token）
    to_save: dict[str, str] = {}
    for key, value in values.items():
        if key not in AI_SETTING_KEYS:
            continue
        value = str(value).strip()
        if AI_SETTING_KEYS[key]["type"] == "secret" and value == "":
            continue
        to_save[key] = value
    set_settings(to_save)

    return {"ok": True, "config": _mask_config(get_ai_config())}


@router.post("/api/ai-config/reset")
def reset_ai_config_api():
    count = clear_ai_settings()
    return {"ok": True, "cleared": count, "config": _mask_config(get_ai_config())}


@router.post("/api/ai-config/test")
async def test_ai_config_api(request: Request):
    """用表单当前值（不必先保存）测试 LLM / Embedding 连通性。

    secret 留空时回退到已保存的 Key，方便只改模型名后直接测试。
    """
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "请求体必须是 JSON"}, status_code=400)
    target = (body.get("target") or "").strip()  # "llm" / "embedding"
    if target not in ("llm", "embedding"):
        return JSONResponse({"ok": False, "error": "target 必须是 llm 或 embedding"}, status_code=400)

    overrides = body.get("config") if isinstance(body.get("config"), dict) else {}
    current = get_ai_config()
    for key in AI_SETTING_KEYS:
        if key in overrides:
            value = str(overrides[key]).strip()
            if AI_SETTING_KEYS[key]["type"] == "secret" and value == "":
                continue
            current[key] = value

    prefix = "LLM" if target == "llm" else "EMBEDDING"
    provider = current.get(f"{prefix}_PROVIDER", "mock")
    base_url = (current.get(f"{prefix}_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    api_key = current.get(f"{prefix}_API_KEY", "")
    model = current.get(f"{prefix}_MODEL", "")

    if provider == "mock":
        return {"ok": True, "provider": "mock", "message": "当前为 mock provider，未发起真实请求"}
    if not api_key:
        return {"ok": False, "provider": provider, "error": "API Key 未配置"}

    import time

    import httpx

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    start = time.monotonic()
    try:
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            if target == "llm":
                resp = client.post(base_url + "/chat/completions", headers=headers, json={
                    "model": model,
                    "messages": [{"role": "user", "content": "请只回复两个字：成功"}],
                    "max_tokens": 512,
                    "temperature": 0,
                    "stream": False,
                })
                latency = int((time.monotonic() - start) * 1000)
                return _test_result(resp, latency, lambda r: _extract_reply(r))
            resp = client.post(base_url + "/embeddings", headers=headers, json={
                "model": model,
                "input": "连通性测试",
            })
            latency = int((time.monotonic() - start) * 1000)
            return _test_result(resp, latency, lambda r: f"向量维度 {len(r['data'][0]['embedding'])}")
    except httpx.HTTPError as e:
        return {"ok": False, "provider": provider, "error": f"请求失败：{e}"}


def _test_result(resp, latency_ms: int, describe) -> dict:
    try:
        result = resp.json()
    except ValueError:
        return {"ok": False, "error": f"非 JSON 响应（HTTP {resp.status_code}）：{resp.text[:200]}"}
    if resp.status_code >= 400:
        message = json_error_message(result) or f"HTTP {resp.status_code}"
        return {"ok": False, "error": f"接口返回错误：{message}"}
    try:
        detail = describe(result)
    except Exception:
        detail = "（响应结构异常，未解析到内容）"
        return {"ok": False, "error": detail}
    return {"ok": True, "latency_ms": latency_ms, "detail": detail}


def json_error_message(result) -> str | None:
    if isinstance(result, dict):
        err = result.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if isinstance(err, str):
            return err
        if result.get("message"):
            return str(result["message"])
    return None


def _extract_reply(result) -> str:
    choices = result.get("choices") if isinstance(result, dict) else None
    choice = choices[0] if choices else None
    message = choice.get("message") if isinstance(choice, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if content:
        return f"模型回复：{content[:80]}"
    return "接口可达，但未解析到回复内容（推理型模型可能只返回了 reasoning 字段）"
