import os
import hashlib
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session
from sqlalchemy import event

# Force mock providers BEFORE any app imports (pydantic-settings reads .env at import time)
os.environ["LLM_PROVIDER"] = "mock"
os.environ["EMBEDDING_PROVIDER"] = "mock"

from app.config import settings
from app import database as db_mod
from app.main import app


@pytest.fixture(autouse=True, scope="session")
def _setup_env(tmp_path_factory):
    """Set up temp DB and clear engine cache before app starts."""
    db_path = tmp_path_factory.getbasetemp() / "test.db"
    settings.DATABASE_URL = f"sqlite:///{db_path}"
    settings.VECTOR_STORE_PATH = tmp_path_factory.getbasetemp() / "vector_store.jsonl"
    settings.IMAGE_DIR = tmp_path_factory.getbasetemp() / "images"
    settings.ARTICLE_OUTPUT_DIR = tmp_path_factory.getbasetemp() / "exported"

    db_mod._engine = None
    db_mod.engine = None

    from app.database import init_db
    init_db()

    @event.listens_for(db_mod._get_engine(), "connect")
    def set_sqlite_timeout(dbapi_conn, connection_record):
        dbapi_conn.execute("PRAGMA busy_timeout=5000")
        dbapi_conn.execute("PRAGMA journal_mode=WAL")


@pytest.fixture(scope="session")
def test_client():
    return TestClient(app)


@pytest.fixture(scope="function")
def session():
    e = db_mod._get_engine()
    with Session(e) as s:
        yield s


def _unique_hash(prefix: str, value: str) -> str:
    ts = str(time.time()).replace(".", "")
    return hashlib.sha256(f"{prefix}:{value}:{ts}".encode()).hexdigest()[:16]
