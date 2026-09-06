import hashlib
import os
import time

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

# Force mock providers BEFORE any app imports (pydantic-settings reads .env at import time)
os.environ["LLM_PROVIDER"] = "mock"
os.environ["EMBEDDING_PROVIDER"] = "mock"

from inkflow import db as db_mod
from inkflow.core.config import settings
from inkflow.main import app


@pytest.fixture(autouse=True, scope="session")
def _setup_env(tmp_path_factory):
    """临时数据库/向量库/图片/导出目录，并把引擎切到测试库。"""
    base = tmp_path_factory.getbasetemp()
    settings.DATABASE_URL = f"sqlite:///{base / 'test.db'}"
    settings.VECTOR_STORE_PATH = base / "vector_store.jsonl"
    settings.IMAGE_DIR = base / "images"
    settings.ARTICLE_OUTPUT_DIR = base / "exported"

    db_mod.reset_engine()
    from inkflow.db import init_db

    init_db()


@pytest.fixture(scope="session")
def test_client():
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="function")
def session():
    with Session(db_mod.get_engine()) as s:
        yield s


def _unique_hash(prefix: str, value: str) -> str:
    ts = str(time.time()).replace(".", "")
    return hashlib.sha256(f"{prefix}:{value}:{ts}".encode()).hexdigest()[:16]
