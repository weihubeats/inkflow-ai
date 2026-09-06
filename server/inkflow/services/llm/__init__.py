"""LLM Provider 工厂与 JSON 解析工具。"""
import json
import re

from inkflow.services.llm.base import (
    BaseLLMProvider,
    LLMError,
    LLMRequest,
    ProviderProfile,
    RetryableLLMError,
)
from inkflow.services.llm.mock import MockLLMProvider
from inkflow.services.llm.openai_compat import OpenAICompatibleLLMProvider

__all__ = [
    "BaseLLMProvider",
    "LLMError",
    "LLMRequest",
    "ProviderProfile",
    "RetryableLLMError",
    "MockLLMProvider",
    "OpenAICompatibleLLMProvider",
    "get_llm_provider",
    "load_json_from_llm",
]


def _to_int(value: str, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value: str, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def get_llm_provider() -> BaseLLMProvider:
    """按运行时配置构造 provider（配置页保存值优先，否则 .env 默认值）。"""
    from inkflow.services.catalog import profile_for_base_url
    from inkflow.services.runtime_config import get_runtime_config

    config = get_runtime_config()
    if config["LLM_PROVIDER"] == "openai":
        base_url = config["LLM_BASE_URL"] or "https://api.openai.com/v1"
        return OpenAICompatibleLLMProvider(
            base_url=base_url,
            api_key=config["LLM_API_KEY"],
            model=config["LLM_MODEL"],
            timeout=_to_int(config["LLM_TIMEOUT"], 300),
            retry_attempts=_to_int(config["LLM_RETRY_ATTEMPTS"], 3),
            retry_backoff=_to_float(config["LLM_RETRY_BACKOFF"], 1.0),
            max_tokens=_to_int(config["LLM_MAX_TOKENS"], 4000),
            profile=profile_for_base_url(base_url),
        )
    return MockLLMProvider()


def load_json_from_llm(text: str) -> dict:
    """从 LLM 回复里提取 JSON：直接解析 → ```json 代码块 → 首个配对大括号。"""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    start = text.find("{")
    if start >= 0:
        depth = 0
        end = start
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass

    raise ValueError(f"Failed to parse JSON from LLM response: {text[:200]}")
