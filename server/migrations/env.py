"""Alembic 环境：元数据来自 SQLModel，连接串来自应用配置。"""
from logging.config import fileConfig

from alembic import context
from sqlmodel import SQLModel

from inkflow.core.config import settings
import inkflow.models  # noqa: F401  确保所有表注册进 metadata
from inkflow.db import sqlite_file_url

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=sqlite_file_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from sqlalchemy import create_engine

    connectable = create_engine(sqlite_file_url(), connect_args={"timeout": 10, "check_same_thread": False})
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite 改列需要 batch 模式
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
