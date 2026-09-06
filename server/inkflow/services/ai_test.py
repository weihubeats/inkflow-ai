"""AI 配置连通性测试（原实现在路由层，v2 下沉到服务）。"""
import time

import httpx

from inkflow.services.runtime_config import get_runtime_config, is_secret


def test_connectivity(target: str, overrides: dict[str, str] | None = None) -> dict:
    """用给定值（不必先保存）测试 LLM / Embedding 连通性。

    secret 留空时回退到已保存的 Key，方便只改模型名后直接测试。
    返回 {ok, provider?, latency_ms?, detail?, error?}。
    """
    overrides = overrides or {}
    current = get_runtime_config()
    for key in list(current):
        if key in overrides:
            value = str(overrides[key]).strip()
            if is_secret(key) and value == "":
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
                return _test_result(resp, latency, _describe_llm)
            resp = client.post(base_url + "/embeddings", headers=headers, json={
                "model": model,
                "input": "连通性测试",
            })
            latency = int((time.monotonic() - start) * 1000)
            return _test_result(resp, latency, _describe_embedding)
    except httpx.HTTPError as e:
        return {"ok": False, "provider": provider, "error": f"请求失败：{e}"}


def _test_result(resp, latency_ms: int, describe) -> dict:
    try:
        result = resp.json()
    except ValueError:
        return {"ok": False, "error": f"非 JSON 响应（HTTP {resp.status_code}）：{resp.text[:200]}"}
    if resp.status_code >= 400:
        message = _json_error_message(result) or f"HTTP {resp.status_code}"
        return {"ok": False, "error": f"接口返回错误：{message}"}
    try:
        detail = describe(result)
    except Exception:
        return {"ok": False, "error": "响应结构异常，未解析到内容"}
    return {"ok": True, "latency_ms": latency_ms, "detail": detail}


def _json_error_message(result) -> str | None:
    if isinstance(result, dict):
        err = result.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if isinstance(err, str):
            return err
        if result.get("message"):
            return str(result["message"])
    return None


def _describe_llm(result) -> str:
    choices = result.get("choices") if isinstance(result, dict) else None
    choice = choices[0] if choices else None
    message = choice.get("message") if isinstance(choice, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if content:
        return f"模型回复：{content[:80]}"
    return "接口可达，但未解析到回复内容（推理型模型可能只返回了 reasoning 字段）"


def _describe_embedding(result) -> str:
    return f"向量维度 {len(result['data'][0]['embedding'])}"
