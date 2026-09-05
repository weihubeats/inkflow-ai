"""LLM Provider 协议与请求/错误类型。"""
from dataclasses import dataclass
from typing import TypedDict


class LLMRequest(TypedDict, total=False):
    system: str
    prompt: str
    task: str  # 供 mock provider 区分任务，也用于日志
    temperature: float
    max_tokens: int
    expect_json: bool


class LLMError(Exception):
    pass


class RetryableLLMError(LLMError):
    """瞬时失败（超时、5xx、响应缺 content、finish_reason=length），重试可能成功。"""


@dataclass
class ProviderProfile:
    """某服务商网关的重试怪癖，数据来源是 model_catalog.json 里对应 base_url
    的 ``profile`` 字段，而不是硬编码在通用 provider 的代码分支里。

    * disable_thinking_on_retry —— 推理型模型偶发只返回 reasoning 不返回 content，
      重试时关掉 thinking。
    * retry_max_tokens_scale —— 重试时 max_tokens 的放大系数（推理消耗输出预算，
      截断后需要更大空间），1.0 表示不变。
    * max_tokens_cap —— 放大后的上限。
    """

    disable_thinking_on_retry: bool = False
    retry_max_tokens_scale: float = 1.0
    max_tokens_cap: int | None = None


DEFAULT_PROFILE = ProviderProfile()


class BaseLLMProvider:
    def complete(self, request: LLMRequest) -> str:
        raise NotImplementedError

    def close(self) -> None:
        pass
