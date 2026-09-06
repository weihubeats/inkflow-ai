"""数据库引擎与会话管理。

* 引擎惰性创建；测试改完 ``settings.DATABASE_URL`` 后调用 :func:`reset_engine` 即可。
* SQLite 连接统一开 ``busy_timeout`` + ``WAL``，多线程读写不再互相踩锁。
* 表结构演进走 Alembic（``migrations/versions/``），启动时 :func:`init_db`
  自动判断：全新库 → ``create_all`` + ``stamp head``；旧库 → ``upgrade head``。
"""
import logging
from pathlib import Path

from sqlalchemy import event, inspect, text
from sqlmodel import Session, SQLModel, create_engine

from inkflow.core.config import settings

logger = logging.getLogger(__name__)

_engine = None


def sqlite_file_url() -> str:
    """把相对路径的 sqlite URL 解析成绝对路径，避免随启动目录漂移。"""
    url = settings.DATABASE_URL
    if url.startswith("sqlite:///"):
        path_str = url[len("sqlite:///"):]
        return f"sqlite:///{Path(path_str).resolve()}"
    return url


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            sqlite_file_url(),
            echo=False,
            connect_args={"timeout": 10, "check_same_thread": False},
        )

        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return _engine


def reset_engine() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None


def get_session() -> Session:
    return Session(get_engine())


def _alembic_config():
    from alembic.config import Config

    cfg = Config(str(Path(__file__).resolve().parents[1] / "migrations.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", sqlite_file_url())
    return cfg


def _alembic_current() -> str | None:
    from alembic.runtime.migration import MigrationContext

    with get_engine().connect() as conn:
        ctx = MigrationContext.configure(conn)
        return ctx.get_current_revision()


def init_db() -> None:
    """建表 / 升级到当前 schema。启动时调用一次。"""
    settings.ensure_paths()
    engine = get_engine()
    existing = inspect(engine).has_table("sources")
    if not existing:
        SQLModel.metadata.create_all(engine)
        # 全新库已由 create_all 建好，标记到最新版本，避免重复执行迁移
        from alembic import command

        command.stamp(_alembic_config(), "head")
        logger.info("Database created at %s", settings.DATABASE_URL)
    else:
        from alembic import command

        command.upgrade(_alembic_config(), "head")
        logger.info("Database at head revision %s", _alembic_current())


def dispose_engine() -> None:
    reset_engine()


def table_columns(table: str) -> set[str]:
    """调试/迁移辅助：某张表现有的列名。"""
    with get_engine().connect() as conn:
        return {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}
