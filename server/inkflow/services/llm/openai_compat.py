"""OpenAI 兼容 Chat Completions Provider。

重试策略里的服务商怪癖（如 SenseNova 推理模型丢 content）不写在代码分支里，
由 :class:`ProviderProfile` 数据驱动，profile 来自 model_catalog.json 中
匹配 base_url 的条目。
"""
import json
import time

import httpx

from inkflow.services.llm.base import (
    BaseLLMProvider,
    LLMError,
    LLMRequest,
    ProviderProfile,
    RetryableLLMError,
)


class OpenAICompatibleLLMProvider(BaseLLMProvider):
    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        model: str = "",
        timeout: int = 300,
        retry_attempts: int = 3,
        retry_backoff: float = 1.0,
        max_tokens: int = 4000,
        profile: ProviderProfile | None = None,
    ):
        if not api_key:
            raise RuntimeError("LLM_API_KEY is required for OpenAI-compatible provider")
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key
        self.model = model
        self._timeout = timeout
        self._retry_attempts = max(1, retry_attempts)
        self._retry_backoff = retry_backoff
        self._max_tokens = max_tokens
        self.profile = profile or ProviderProfile()

    def complete(self, request: LLMRequest) -> str:
        system = request.get("system", "")
        prompt = request.get("prompt", "")
        temperature = request.get("temperature", 0.7)
        max_tokens = request.get("max_tokens", self._max_tokens)

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        data = {"model": self.model, "messages": messages, "temperature": temperature,
                "max_tokens": max_tokens, "stream": False}

        if request.get("expect_json"):
            data["response_format"] = {"type": "json_object"}

        last_error: LLMError | None = None
        for attempt in range(self._retry_attempts):
            payload = self._retry_payload(data, max_tokens, attempt)
            try:
                # 每次调用新建 client，保证 provider 可安全跨线程使用
                with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
                    resp = client.post(self.base_url + "/chat/completions", headers=headers, json=payload)
                try:
                    result = resp.json()
                except ValueError:
                    raise RetryableLLMError(
                        f"LLM API returned non-JSON response (HTTP {resp.status_code}): {resp.text[:300]}"
                    )
                if resp.status_code >= 500:
                    raise RetryableLLMError(
                        f"LLM API error (HTTP {resp.status_code}): {json.dumps(result, ensure_ascii=False)[:500]}"
                    )
                if resp.status_code >= 400:
                    raise LLMError(
                        f"LLM API error (HTTP {resp.status_code}): {json.dumps(result, ensure_ascii=False)[:500]}"
                    )
                content = self._extract_content(result)
                try:
                    finish = result["choices"][0].get("finish_reason")
                except Exception:
                    finish = None
                if finish == "length":
                    # 输出被截断在半句话；重试并放大输出预算
                    raise RetryableLLMError(
                        f"LLM response truncated (finish_reason=length): {content[-80:]}"
                    )
                return content
            except RetryableLLMError as e:
                last_error = e
            except LLMError:
                raise
            except httpx.HTTPError as e:
                last_error = LLMError(f"LLM API call failed: {str(e)}")
            except Exception as e:
                raise LLMError(f"LLM API call failed: {str(e)}")
            if attempt + 1 < self._retry_attempts:
                time.sleep(self._retry_backoff * (attempt + 1))
        raise last_error or LLMError("LLM API call failed: unknown error")

    def _retry_payload(self, base: dict, max_tokens: int, attempt: int) -> dict:
        """第 attempt 次重试的 payload：按 profile 关 thinking / 放大输出预算。"""
        if attempt == 0:
            return dict(base)
        payload = dict(base)
        profile = self.profile
        if profile.disable_thinking_on_retry:
            payload["thinking"] = {"type": "disabled"}
        scale = profile.retry_max_tokens_scale**attempt
        if scale != 1.0:
            bumped = int(max_tokens * scale)
            if profile.max_tokens_cap:
                bumped = min(bumped, profile.max_tokens_cap)
            payload["max_tokens"] = max(bumped, max_tokens)
        return payload

    @staticmethod
    def _extract_content(result: dict) -> str:
        """跨网关提取回复文本。

        推理模型（如 SenseNova flash-lite）响应不完整时可能只有 ``reasoning``
        而没有 ``content``，视为可重试；部分网关把答案放在 ``choices[0].text``。
        """
        try:
            choice = result["choices"][0]
        except Exception:
            raise RetryableLLMError(
                "LLM API response has no choices: " + json.dumps(result, ensure_ascii=False)[:500]
            )

        message = choice.get("message")
        if isinstance(message, str):
            return message
        if isinstance(message, dict):
            content = message.get("content")
            if content:
                return content
            reasoning = message.get("reasoning") or message.get("reasoning_content")
            if reasoning:
                raise RetryableLLMError(
                    "LLM API returned reasoning but no content (incomplete response): "
                    + json.dumps(result, ensure_ascii=False)[:200]
                )
        text = choice.get("text")
        if text:
            return text

        raise RetryableLLMError(
            "LLM API returned no usable content. Raw response: "
            + json.dumps(result, ensure_ascii=False)[:500]
        )
