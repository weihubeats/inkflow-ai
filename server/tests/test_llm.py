from unittest.mock import MagicMock, patch

import pytest

from inkflow.services.llm import OpenAICompatibleLLMProvider, ProviderProfile, RetryableLLMError

_SENSENOVA_LIKE = ProviderProfile(disable_thinking_on_retry=True, retry_max_tokens_scale=2.0, max_tokens_cap=16000)


def test_extract_content_ok():
    result = {"choices": [{"message": {"role": "assistant", "content": "答案"}}]}
    assert OpenAICompatibleLLMProvider._extract_content(result) == "答案"


def test_extract_content_reasoning_only_is_retryable():
    result = {"choices": [{"message": {"role": "assistant", "reasoning": "thinking..."}}]}
    with pytest.raises(RetryableLLMError):
        OpenAICompatibleLLMProvider._extract_content(result)


def test_extract_content_no_choices_is_retryable():
    with pytest.raises(RetryableLLMError):
        OpenAICompatibleLLMProvider._extract_content({"error": "boom"})


def test_retry_payload_default_profile_changes_nothing():
    prov = OpenAICompatibleLLMProvider(base_url="http://llm.test/v1", api_key="k", model="m")
    base = {"model": "m", "max_tokens": 4000}
    assert prov._retry_payload(base, 4000, 1) == base


def test_retry_payload_profile_disables_thinking_and_scales_tokens():
    prov = OpenAICompatibleLLMProvider(base_url="http://llm.test/v1", api_key="k", model="m", profile=_SENSENOVA_LIKE)
    base = {"model": "m", "max_tokens": 4000}
    retry = prov._retry_payload(base, 4000, 1)
    assert retry["thinking"] == {"type": "disabled"}
    assert retry["max_tokens"] == 8000

    # 放大受 cap 限制：4000 * 2^2 = 16000 = cap
    retry2 = prov._retry_payload(base, 4000, 2)
    assert retry2["max_tokens"] == 16000


def test_complete_retries_with_thinking_disabled():
    calls = []

    def fake_post(url, headers=None, json=None):
        calls.append(json)
        call = MagicMock()
        call.status_code = 200
        if json.get("thinking") == {"type": "disabled"}:
            call.json.return_value = {"choices": [{"message": {"role": "assistant", "content": "OK"}}]}
        else:
            call.json.return_value = {"choices": [{"message": {"role": "assistant", "reasoning": "thinking"}}]}
        return call

    client = MagicMock()
    client.__enter__.return_value = client
    client.post.side_effect = fake_post

    prov = OpenAICompatibleLLMProvider(
        base_url="http://llm.test/v1", api_key="k", model="m",
        retry_attempts=3, retry_backoff=0, profile=_SENSENOVA_LIKE,
    )
    with patch("httpx.Client", return_value=client):
        out = prov.complete({"prompt": "hi"})

    assert out == "OK"
    assert len(calls) == 2
    assert "thinking" not in calls[0]
    assert calls[1]["thinking"] == {"type": "disabled"}


def test_complete_gives_up_after_retries():
    def fake_post(url, headers=None, json=None):
        call = MagicMock()
        call.status_code = 200
        call.json.return_value = {"choices": [{"message": {"role": "assistant", "reasoning": "thinking"}}]}
        return call

    client = MagicMock()
    client.__enter__.return_value = client
    client.post.side_effect = fake_post

    prov = OpenAICompatibleLLMProvider(
        base_url="http://llm.test/v1", api_key="k", model="m",
        retry_attempts=2, retry_backoff=0,
    )
    with patch("httpx.Client", return_value=client):
        with pytest.raises(RetryableLLMError):
            prov.complete({"prompt": "hi"})


def test_complete_retries_on_truncated_response():
    calls = []

    def fake_post(url, headers=None, json=None):
        calls.append(json)
        call = MagicMock()
        call.status_code = 200
        if json.get("thinking") == {"type": "disabled"}:
            call.json.return_value = {
                "choices": [{"message": {"role": "assistant", "content": "完整内容"}, "finish_reason": "stop"}]
            }
        else:
            call.json.return_value = {
                "choices": [{"message": {"role": "assistant", "content": "内容被截断了..."}, "finish_reason": "length"}]
            }
        return call

    client = MagicMock()
    client.__enter__.return_value = client
    client.post.side_effect = fake_post

    prov = OpenAICompatibleLLMProvider(
        base_url="http://llm.test/v1", api_key="k", model="m",
        retry_attempts=3, retry_backoff=0, profile=_SENSENOVA_LIKE,
    )
    with patch("httpx.Client", return_value=client):
        out = prov.complete({"prompt": "hi"})

    assert out == "完整内容"
    assert len(calls) == 2
    # 截断重试时按 profile 放大 max_tokens（4000 -> 8000）
    assert calls[1]["max_tokens"] == 8000
    assert calls[1]["thinking"] == {"type": "disabled"}


def test_complete_4xx_does_not_retry():
    def fake_post(url, headers=None, json=None):
        call = MagicMock()
        call.status_code = 400
        call.json.return_value = {"error": {"message": "bad request"}}
        return call

    client = MagicMock()
    client.__enter__.return_value = client
    client.post.side_effect = fake_post

    prov = OpenAICompatibleLLMProvider(
        base_url="http://llm.test/v1", api_key="k", model="m",
        retry_attempts=3, retry_backoff=0,
    )
    with patch("httpx.Client", return_value=client):
        with pytest.raises(Exception) as ei:
            prov.complete({"prompt": "hi"})

    assert client.post.call_count == 1
    assert "400" in str(ei.value)


def test_load_json_from_llm_variants():
    from inkflow.services.llm import load_json_from_llm

    assert load_json_from_llm('{"a": 1}') == {"a": 1}
    assert load_json_from_llm('```json\n{"a": 2}\n```') == {"a": 2}
    assert load_json_from_llm('前置说明 {"a": 3} 后缀') == {"a": 3}
    with pytest.raises(ValueError):
        load_json_from_llm("完全不是 JSON")
