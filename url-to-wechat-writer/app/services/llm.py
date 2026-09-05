import hashlib
import json
import math
import numpy as np
from typing import TypedDict


class LLMRequest(TypedDict, total=False):
    system: str
    prompt: str
    task: str
    temperature: float
    max_tokens: int
    expect_json: bool


class LLMError(Exception):
    pass


class _RetryableError(LLMError):
    """Transient failure (timeout, 5xx, or response without content) that may
    succeed on a retry. Reasoning models like SenseNova flash-lite
    intermittently return responses that contain only 'reasoning' and no
    'content'; a retry usually succeeds."""


class BaseLLMProvider:
    def complete(self, request: LLMRequest) -> str:
        raise NotImplementedError


class MockLLMProvider(BaseLLMProvider):
    def complete(self, request: LLMRequest) -> str:
        task = request.get("task", "")
        prompt = request.get("prompt", "")
        system = request.get("system", "")

        if task == "understand":
            return json.dumps({
                "summary": "这是一篇关于该素材的模拟摘要，用于测试和验证生成流程。",
                "key_points": ["第一个关键信息点", "第二个关键信息点", "第三个关键信息点"],
                "angles": [
                    {"name": "技术解读", "reason": "适合开发者读者，可以深入理解底层原理"},
                    {"name": "趋势观察", "reason": "适合公众号传播，讨论行业趋势"},
                    {"name": "实战指南", "reason": "可以转化为操作建议，实用性强"},
                ],
                "recommended_angle": "技术解读",
                "category": "tech_share",
            })

        if task == "outline":
            return json.dumps({
                "angle": "技术解读",
                "sections": [
                    {"id": "section-1", "title": "开头引入", "goal": "说明这件事为什么值得关注"},
                    {"id": "section-2", "title": "核心内容", "goal": "拆解主要信息"},
                    {"id": "section-3", "title": "关键亮点", "goal": "总结亮点"},
                    {"id": "section-4", "title": "对读者的启发", "goal": "给出可执行建议"},
                    {"id": "section-5", "title": "结尾总结", "goal": "收束全文"},
                ],
            })

        if task == "section":
            section_title = request.get("prompt", "段落")
            return f"## {section_title}\n\n这是模拟生成的段落内容，用于测试生成流程。"

        if task == "article":
            return "## 开头引入\n\n这是整篇模拟文章的开头引入段落，用于测试整篇生成流程。\n\n## 核心内容\n\n这是模拟文章的核心内容段落。\n\n## 结尾总结\n\n这是模拟文章的结尾总结。项目地址：https://github.com/a/b"

        if task == "titles":
            titles = [
                {"text": f"模拟标题 {i + 1}", "style": ["干货型", "资讯型", "悬念型", "专业型", "观点型", "实战型", "趋势型", "问题型", "总结型", "轻量爆款型"][i], "score": round(8.5 - i * 0.15, 1)}
                for i in range(10)
            ]
            return json.dumps({"titles": titles})

        if task == "rewrite":
            return prompt[:200] if prompt else "这是改写后的模拟内容。"

        if task == "style_rules":
            return json.dumps({
                "rules": [
                    "开头不超过 120 字，尽快进入主题",
                    "标题避免过度震惊体",
                    "技术文章需要给出读者可执行建议",
                    "段落保持短小，适合移动端阅读",
                ]
            })

        if task == "style_import":
            return json.dumps({
                "articles": [
                    {
                        "title": "模拟文章",
                        "format": "小标题分节，开头直接抛出观点",
                        "paragraph": "短段落，每段 1-3 句",
                        "tone": "口语化，像朋友聊天，常用语气词",
                        "punctuation": "句尾一律不加句号，短句直接断行",
                    }
                ],
                "category": "tech_share",
                "style_rules": [
                    "句尾一律不加句号，短句直接断行",
                    "段落保持短小，每段不超过 80 字",
                    "多用口语词和语气词，像朋友聊天",
                    "小标题口语化，避免书面腔",
                    "开头直接抛出核心观点，不做铺垫",
                    "避免 AI 腔（首先、其次、总之）",
                    "适当使用加粗强调重点",
                    "结尾给读者明确建议",
                ],
            })

        if task == "classify":
            return json.dumps({
                "category": "tech_share",
                "reason": "这是模拟分类结果。",
            })

        if task == "repo_summary":
            names = re.findall(r"- ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)：", prompt)
            return json.dumps({
                "repos": [
                    {"full_name": n, "summary": f"模拟说明：{n} 是今天的热门开源项目，值得关注。"}
                    for n in names[:10]
                ]
            })

        return "模拟回复"


class OpenAICompatibleLLMProvider(BaseLLMProvider):
    def __init__(self, base_url: str = "", api_key: str = "", model: str = "", timeout: int = 300,
                 retry_attempts: int = 3, retry_backoff: float = 1.0, max_tokens: int = 4000):
        if not api_key:
            raise RuntimeError("LLM_API_KEY is required for OpenAI-compatible provider")
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key
        self.model = model
        self._timeout = timeout
        self._retry_attempts = max(1, retry_attempts)
        self._retry_backoff = retry_backoff
        self._max_tokens = max_tokens

    def complete(self, request: LLMRequest) -> str:
        import time as _time
        import httpx
        system = request.get("system", "")
        prompt = request.get("prompt", "")
        temperature = request.get("temperature", 0.7)
        max_tokens = request.get("max_tokens", self._max_tokens)

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        data = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens, "stream": False}

        if request.get("expect_json"):
            data["response_format"] = {"type": "json_object"}

        last_error: LLMError | None = None
        for attempt in range(self._retry_attempts):
            payload = dict(data)
            if attempt > 0:
                # SenseNova flash-lite drops `content` when the reasoning phase
                # runs too long; retry without thinking so content is produced.
                payload["thinking"] = {"type": "disabled"}
                # Reasoning also consumes the output budget; on retry give the
                # content more room so it isn't truncated again.
                payload["max_tokens"] = min(max_tokens * (attempt + 1), 16000)
            try:
                # Fresh client per call so the provider is safe to use across threads
                with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
                    resp = client.post(self.base_url + "/chat/completions", headers=headers, json=payload)
                try:
                    result = resp.json()
                except ValueError:
                    raise _RetryableError(
                        f"LLM API returned non-JSON response (HTTP {resp.status_code}): {resp.text[:300]}"
                    )
                if resp.status_code >= 500:
                    raise _RetryableError(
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
                    # Output hit the token limit and was cut mid-sentence;
                    # retry with thinking disabled + a larger max_tokens.
                    raise _RetryableError(
                        f"LLM response truncated (finish_reason=length): {content[-80:]}"
                    )
                return content
            except _RetryableError as e:
                last_error = e
            except LLMError:
                raise
            except httpx.HTTPError as e:
                last_error = LLMError(f"LLM API call failed: {str(e)}")
            except Exception as e:
                raise LLMError(f"LLM API call failed: {str(e)}")
            if attempt + 1 < self._retry_attempts:
                _time.sleep(self._retry_backoff * (attempt + 1))
        raise last_error or LLMError("LLM API call failed: unknown error")

    @staticmethod
    def _extract_content(result: dict) -> str:
        """Extract the completion text across provider response shapes.

        Reasoning models (e.g. SenseNova flash-lite) may omit ``message.content``
        entirely and only include ``reasoning`` when the response is incomplete;
        such responses are treated as retryable. Some gateways put the answer in
        ``choices[0].text`` instead.
        """
        try:
            choice = result["choices"][0]
        except Exception:
            raise _RetryableError(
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
                raise _RetryableError(
                    "LLM API returned reasoning but no content (incomplete response): "
                    + json.dumps(result, ensure_ascii=False)[:200]
                )
        text = choice.get("text")
        if text:
            return text

        raise _RetryableError(
            "LLM API returned no usable content. Raw response: "
            + json.dumps(result, ensure_ascii=False)[:500]
        )

    def close(self) -> None:
        pass


def get_llm_provider() -> BaseLLMProvider:
    """按运行时 AI 配置（AI 配置页保存值优先，否则 .env）构造 provider。"""
    from app.services.app_settings_service import get_ai_config

    config = get_ai_config()
    if config["LLM_PROVIDER"] == "openai":
        return OpenAICompatibleLLMProvider(
            base_url=config["LLM_BASE_URL"] or "https://api.openai.com/v1",
            api_key=config["LLM_API_KEY"],
            model=config["LLM_MODEL"],
            timeout=_to_int(config["LLM_TIMEOUT"], 300),
            retry_attempts=_to_int(config["LLM_RETRY_ATTEMPTS"], 3),
            retry_backoff=_to_float(config["LLM_RETRY_BACKOFF"], 1.0),
            max_tokens=_to_int(config["LLM_MAX_TOKENS"], 4000),
        )
    return MockLLMProvider()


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


def load_json_from_llm(text: str) -> dict:
    text = text.strip()
    # Try direct JSON
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try extracting from ```json ... ``` block
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # Try finding { ... } in the text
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


import re
