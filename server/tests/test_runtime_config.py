"""运行时配置注册表：合并语义、类型转换、secret 掩码、provider 构造联动。"""
import pytest

from inkflow.core.config import SETTING_SPECS, env_default, mask_secret, setting_spec
from inkflow.services.runtime_config import (
    clear_runtime_config,
    get_runtime_config,
    get_runtime_config_typed,
    set_runtime_config,
)


@pytest.fixture(autouse=True)
def _clean_overrides():
    clear_runtime_config()
    yield
    clear_runtime_config()


def test_registry_specs_consistent():
    keys = [s.key for s in SETTING_SPECS]
    assert len(keys) == len(set(keys))
    for spec in SETTING_SPECS:
        assert spec.group in ("ai", "fetch", "generate")
        assert spec.label


def test_defaults_come_from_env_settings():
    config = get_runtime_config()
    assert config["LLM_PROVIDER"] == "mock"
    assert config["WECHAT_ACCOUNT_NAME"] == "小奏技术"
    assert config["READER_API_BASE_URL"].startswith("https://")


def test_override_wins_then_clear_falls_back():
    set_runtime_config({"LLM_MODEL": "override-model"})
    assert get_runtime_config()["LLM_MODEL"] == "override-model"

    set_runtime_config({"LLM_MODEL": ""})  # 空串 = 清除覆盖
    assert get_runtime_config()["LLM_MODEL"] == env_default("LLM_MODEL")


def test_unknown_key_ignored():
    set_runtime_config({"NOT_A_KEY": "x"})
    assert "NOT_A_KEY" not in get_runtime_config()


def test_typed_coercion():
    set_runtime_config({"MAX_IMAGES_PER_ARTICLE": "7", "STYLE_RULE_FABRICATION_FILTER": "false",
                        "LLM_RETRY_BACKOFF": "0.5"})
    typed = get_runtime_config_typed()
    assert typed["MAX_IMAGES_PER_ARTICLE"] == 7
    assert typed["STYLE_RULE_FABRICATION_FILTER"] is False
    assert typed["LLM_RETRY_BACKOFF"] == 0.5
    from pathlib import Path

    assert isinstance(typed["ARTICLE_OUTPUT_DIR"], Path)


def test_clear_by_group():
    set_runtime_config({"LLM_MODEL": "x", "REQUEST_TIMEOUT": "9"})
    cleared = clear_runtime_config(group="fetch")
    assert cleared == 1
    assert get_runtime_config()["LLM_MODEL"] == "x"
    assert get_runtime_config()["REQUEST_TIMEOUT"] == env_default("REQUEST_TIMEOUT")


def test_mask_secret():
    assert mask_secret("") == ""
    assert mask_secret("short") == "***"
    assert mask_secret("sk-1234567890abcd") == "sk-1****abcd"


def test_saved_config_drives_llm_provider(monkeypatch):
    from inkflow.services.llm import OpenAICompatibleLLMProvider, get_llm_provider

    set_runtime_config({
        "LLM_PROVIDER": "openai",
        "LLM_BASE_URL": "https://api.deepseek.com/v1",
        "LLM_API_KEY": "sk-test",
        "LLM_MODEL": "deepseek-chat",
        "LLM_TIMEOUT": "123",
        "LLM_MAX_TOKENS": "512",
    })
    provider = get_llm_provider()
    assert isinstance(provider, OpenAICompatibleLLMProvider)
    assert provider.base_url == "https://api.deepseek.com/v1"
    assert provider.model == "deepseek-chat"
    assert provider._timeout == 123
    assert provider._max_tokens == 512
    # deepseek 的 base_url 在目录里没有 profile → 默认（不改 payload）
    assert provider.profile.disable_thinking_on_retry is False


def test_saved_config_drives_embedding_provider():
    from inkflow.services.embeddings import MockEmbeddingProvider, get_embedding_provider

    set_runtime_config({"EMBEDDING_PROVIDER": "openai", "EMBEDDING_API_KEY": "", "EMBEDDING_BASE_URL": ""})
    # openai provider 但缺 key → 构造时报错
    with pytest.raises(RuntimeError):
        get_embedding_provider()

    clear_runtime_config()
    assert isinstance(get_embedding_provider(), MockEmbeddingProvider)


def test_catalog_profile_for_sensenova_gateway():
    from inkflow.services.catalog import profile_for_base_url

    profile = profile_for_base_url("https://token.sensenova.cn/v1")
    assert profile.disable_thinking_on_retry is True
    assert profile.retry_max_tokens_scale == 2.0
    assert profile.max_tokens_cap == 16000

    default = profile_for_base_url("https://api.deepseek.com/v1")
    assert default.disable_thinking_on_retry is False


def test_group_scoped_config_view():
    fetch_only = get_runtime_config(group="fetch")
    assert "REQUEST_TIMEOUT" in fetch_only
    assert "LLM_MODEL" not in fetch_only
