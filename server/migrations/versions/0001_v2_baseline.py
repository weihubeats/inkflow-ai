"""v2 基线迁移。

* 全新库：启动时 create_all + stamp head，本迁移不会执行。
* v1 存量库：补建缺失的表，删除随功能砍掉的 prompt_templates（prompt 已改为
  直接管理 .j2 文件）与 trending_repos（Trending 功能移除）两张表。
"""
import logging

from alembic import op

revision = "0001_v2_baseline"
down_revision = None
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

_DROPPED_TABLES = ("prompt_templates", "trending_repos")


def upgrade() -> None:
    from sqlmodel import SQLModel
    import inkflow.models  # noqa: F401

    bind = op.get_bind()
    SQLModel.metadata.create_all(bind)

    from sqlalchemy import inspect

    existing = inspect(bind).get_table_names()
    for table in _DROPPED_TABLES:
        if table in existing:
            logger.info("Dropping legacy table %s", table)
            op.drop_table(table)


def downgrade() -> None:
    # v1 结构无法完整还原（缺 prompt_templates/trending_repos 内容），不做支持
    pass
