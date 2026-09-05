import hashlib
import math
import numpy as np
from typing import Any


class BaseEmbeddingProvider:
    dimension: int = 64

    def embed(self, text: str) -> list[float]:
        raise NotImplementedError

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]


class MockEmbeddingProvider(BaseEmbeddingProvider):
    dimension: int = 64

    def embed(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        values = []
        for i in range(self.dimension):
            byte_val = digest[i % len(digest)]
            # Generate deterministic value from byte
            combined = (byte_val + i * 7 + len(text) % 256) % 256
            val = (combined / 255.0) * 2.0 - 1.0  # [-1, 1]
            values.append(val)
        # L2 normalize
        arr = np.array(values, dtype=np.float64)
        norm = np.linalg.norm(arr)
        if norm > 0:
            arr = arr / norm
        return [float(v) for v in arr]


class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    dimension: int = 1536

    def __init__(self, base_url: str = "", api_key: str = "", model: str = ""):
        import httpx
        if not api_key:
            raise RuntimeError("EMBEDDING_API_KEY is required for OpenAI embedding provider")
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self._client = httpx.Client(timeout=30, follow_redirects=True)

    def embed(self, text: str) -> list[float]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        data = {"model": self.model, "input": text}
        try:
            resp = self._client.post(self.base_url + "/embeddings", headers=headers, json=data)
            resp.raise_for_status()
            result = resp.json()
            embedding = result["data"][0]["embedding"]
            if self.dimension != len(embedding):
                self.dimension = len(embedding)
            return embedding
        except Exception as e:
            raise RuntimeError(f"Embedding API call failed: {str(e)}")

    def close(self) -> None:
        self._client.close()


def get_embedding_provider() -> BaseEmbeddingProvider:
    """按运行时 AI 配置（AI 配置页保存值优先，否则 .env）构造 provider。"""
    from app.services.app_settings_service import get_ai_config

    config = get_ai_config()
    if config["EMBEDDING_PROVIDER"] == "openai":
        return OpenAIEmbeddingProvider(
            base_url=config["EMBEDDING_BASE_URL"] or "https://api.openai.com/v1",
            api_key=config["EMBEDDING_API_KEY"],
            model=config["EMBEDDING_MODEL"],
        )
    return MockEmbeddingProvider()
