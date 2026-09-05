from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.main import app
from app.services.app_settings_service import clear_ai_settings, mask_secret
from app.services.llm import MockLLMProvider, OpenAICompatibleLLMProvider, get_llm_provider

client = None


@pytest.fixture(autouse=True)
def _clean_ai_settings():
    """每个用例结束后清除配置覆盖，避免影响其他测试文件（同一 session 级 DB）。"""
    yield
    clear_ai_settings()


@pytest.fixture(scope="module")
def api():
    # 不进上下文 → 不触发 lifespan/seed，与 conftest 的 test_client 行为一致，避免污染共享 DB
    from fastapi.testclient import TestClient
    yield TestClient(app)


def test_mask_secret():
    assert mask_secret("") == ""
    assert mask_secret(None) == ""
    assert mask_secret("short") == "***"
    assert mask_secret("sk-1234567890abcd") == "sk-1****abcd"


def test_ai_config_page_renders(api):
    resp = api.get("/settings/ai")
    assert resp.status_code == 200
    assert "AI 配置" in resp.text
    assert "LLM_API_KEY" in resp.text


def test_model_catalog_api(api):
    """目录接口返回 SenseNova 6.7 系列（用户当前在用）及官方兼容模式模型。"""
    resp = api.get("/api/model-catalog")
    assert resp.status_code == 200
    catalog = resp.json()
    providers = {p["key"]: p for p in catalog["providers"]}
    assert "sensenova" in providers

    sensenova = providers["sensenova"]
    urls = {b["url"] for b in sensenova["base_urls"]}
    assert "https://token.sensenova.cn/v1" in urls
    assert "https://api.sensenova.cn/compatible-mode/v2" in urls

    chat_ids = {m["id"] for m in sensenova["chat_models"]}
    assert "sensenova-6.7-flash-lite" in chat_ids
    assert "SenseNova-V6.5-Turbo" in chat_ids
    assert "SenseChat-5" in chat_ids


def test_ai_config_page_renders_presets(api):
    """页面应渲染出服务商预设下拉，选项来自目录。"""
    resp = api.get("/settings/ai")
    assert resp.status_code == 200
    assert 'id="llm-preset"' in resp.text
    assert 'id="embedding-preset"' in resp.text
    assert "SenseNova 日日新（商汤）" in resp.text
    assert "const CATALOG = " in resp.text  # 目录数据内嵌供 JS 使用


def test_model_catalog_missing_file_is_safe(monkeypatch):
    """目录文件缺失/损坏时返回空目录，页面不报错。"""
    from app.services import model_catalog

    monkeypatch.setattr(model_catalog, "CATALOG_PATH", Path("/nonexistent/model_catalog.json"))
    assert model_catalog.get_catalog() == {"providers": []}


def test_get_ai_config_defaults(api):
    resp = api.get("/api/ai-config")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    config = data["config"]
    # 默认 mock provider（conftest 强制）；Key 来自 .env，若已配置则必须掩码
    assert config["LLM_PROVIDER"] == "mock"
    masked = config["LLM_API_KEY"]["masked"]
    if config["LLM_API_KEY"]["configured"]:
        assert "****" in masked
        assert "sk-test-token" not in masked  # 测试中保存过的明文不得出现在掩码里


def test_save_config_applies_to_provider(api):
    resp = api.post("/api/ai-config", json={"config": {
        "LLM_PROVIDER": "openai",
        "LLM_BASE_URL": "http://llm.test/v1/",
        "LLM_API_KEY": "sk-test-token",
        "LLM_MODEL": "test-model",
        "LLM_MAX_TOKENS": 8000,
        "LLM_TIMEOUT": 60,
    }})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["config"]["LLM_API_KEY"]["configured"] is True

    provider = get_llm_provider()
    assert isinstance(provider, OpenAICompatibleLLMProvider)
    # base_url 末尾斜杠被归一化
    assert provider.base_url == "http://llm.test/v1"
    assert provider.api_key == "sk-test-token"
    assert provider.model == "test-model"
    assert provider._max_tokens == 8000
    assert provider._timeout == 60

    # 未传的字段保持 .env 默认
    resp = api.get("/api/ai-config")
    assert resp.json()["config"]["LLM_RETRY_ATTEMPTS"] == "3"


def test_save_empty_secret_keeps_existing_key(api):
    api.post("/api/ai-config", json={"config": {
        "LLM_PROVIDER": "openai", "LLM_BASE_URL": "http://llm.test/v1",
        "LLM_API_KEY": "sk-keep-me", "LLM_MODEL": "m",
    }})
    # 只改模型名，Key 留空 → Key 不被清除
    api.post("/api/ai-config", json={"config": {"LLM_MODEL": "new-model", "LLM_API_KEY": ""}})
    provider = get_llm_provider()
    assert provider.api_key == "sk-keep-me"
    assert provider.model == "new-model"


def test_clear_plain_field_falls_back_to_env(api):
    from app.config import settings

    api.post("/api/ai-config", json={"config": {"LLM_BASE_URL": "http://override.test/v1"}})
    api.post("/api/ai-config", json={"config": {"LLM_BASE_URL": ""}})
    resp = api.get("/api/ai-config")
    # 清空覆盖后回退到 .env 中的值（本仓库 .env 配了 sensenova，不一定是空串）
    assert resp.json()["config"]["LLM_BASE_URL"] == str(settings.LLM_BASE_URL)


def test_reset_config(api):
    api.post("/api/ai-config", json={"config": {
        "LLM_PROVIDER": "openai", "LLM_MODEL": "m",
    }})
    assert get_llm_provider().__class__ is OpenAICompatibleLLMProvider
    resp = api.post("/api/ai-config/reset")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    # 重置后回退到 .env/conftest 的 mock provider
    assert get_llm_provider().__class__ is MockLLMProvider


def test_test_endpoint_mock_provider(api):
    resp = api.post("/api/ai-config/test", json={"target": "llm", "config": {
        "LLM_PROVIDER": "mock", "LLM_BASE_URL": "", "LLM_API_KEY": "", "LLM_MODEL": "",
    }})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["provider"] == "mock"


def test_test_endpoint_llm_http(api):
    def fake_client(timeout=None, follow_redirects=None):
        c = MagicMock()
        c.__enter__.return_value = c
        c.post.return_value = _resp(200, {"choices": [{"message": {"role": "assistant", "content": "成功"}}]})
        return c

    def _resp(status, payload):
        m = MagicMock()
        m.status_code = status
        m.json.return_value = payload
        return m

    with patch("httpx.Client", side_effect=fake_client):
        resp = api.post("/api/ai-config/test", json={"target": "llm", "config": {
            "LLM_PROVIDER": "openai", "LLM_BASE_URL": "http://llm.test/v1",
            "LLM_API_KEY": "sk-live", "LLM_MODEL": "m",
        }})
    data = resp.json()
    assert data["ok"] is True
    assert "成功" in data["detail"]
    assert "latency_ms" in data


def test_test_endpoint_llm_auth_error(api):
    def _resp(status, payload):
        m = MagicMock()
        m.status_code = status
        m.json.return_value = payload
        return m

    client_mock = MagicMock()
    client_mock.__enter__.return_value = client_mock
    client_mock.post.return_value = _resp(401, {"error": {"message": "Invalid API key"}})

    with patch("httpx.Client", return_value=client_mock):
        resp = api.post("/api/ai-config/test", json={"target": "llm", "config": {
            "LLM_PROVIDER": "openai", "LLM_BASE_URL": "http://llm.test/v1",
            "LLM_API_KEY": "sk-bad", "LLM_MODEL": "m",
        }})
    data = resp.json()
    assert data["ok"] is False
    assert "Invalid API key" in data["error"]


def test_test_endpoint_missing_key(api, monkeypatch):
    """完全没有任何 Key 时应报错提示，而不是发起无鉴权请求。"""
    from app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "LLM_API_KEY", "")
    resp = api.post("/api/ai-config/test", json={"target": "llm", "config": {
        "LLM_PROVIDER": "openai", "LLM_API_KEY": "", "LLM_MODEL": "m",
    }})
    data = resp.json()
    assert data["ok"] is False
    assert "API Key" in data["error"]


def test_test_endpoint_empty_key_falls_back_to_saved(api):
    """测试时 Key 留空 → 回退到已保存的 Key，便于只改模型名后直接测试。"""
    api.post("/api/ai-config", json={"config": {"LLM_API_KEY": "sk-saved-key"}})

    captured = {}

    def fake_client(timeout=None, follow_redirects=None):
        c = MagicMock()
        c.__enter__.return_value = c

        def post(url, headers=None, json=None):
            captured["headers"] = headers
            m = MagicMock()
            m.status_code = 200
            m.json.return_value = {"choices": [{"message": {"role": "assistant", "content": "成功"}}]}
            return m

        c.post.side_effect = post
        return c

    with patch("httpx.Client", side_effect=fake_client):
        resp = api.post("/api/ai-config/test", json={"target": "llm", "config": {
            "LLM_PROVIDER": "openai", "LLM_BASE_URL": "http://llm.test/v1",
            "LLM_API_KEY": "", "LLM_MODEL": "m",
        }})
    assert resp.json()["ok"] is True
    assert captured["headers"]["Authorization"] == "Bearer sk-saved-key"


def test_test_endpoint_bad_target(api):
    resp = api.post("/api/ai-config/test", json={"target": "nope", "config": {}})
    assert resp.status_code == 400


def test_test_endpoint_embedding_http(api):
    def _resp(status, payload):
        m = MagicMock()
        m.status_code = status
        m.json.return_value = payload
        return m

    client_mock = MagicMock()
    client_mock.__enter__.return_value = client_mock
    client_mock.post.return_value = _resp(200, {"data": [{"embedding": [0.1] * 1536}]})

    with patch("httpx.Client", return_value=client_mock):
        resp = api.post("/api/ai-config/test", json={"target": "embedding", "config": {
            "EMBEDDING_PROVIDER": "openai", "EMBEDDING_BASE_URL": "http://emb.test/v1",
            "EMBEDDING_API_KEY": "sk-live", "EMBEDDING_MODEL": "e",
        }})
    data = resp.json()
    assert data["ok"] is True
    assert "1536" in data["detail"]
