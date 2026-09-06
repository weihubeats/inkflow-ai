"""恢复 TrendingRepo 表（v2 基线迁移中曾随功能下线一起删除，现已恢复该功能）。"""

from alembic import op
import sqlmodel

revision = "0002_restore_trending_repos"
down_revision = "0001_v2_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    import inkflow.models  # noqa: F401  注册表结构
    from sqlmodel import SQLModel

    bind = op.get_bind()
    table = SQLModel.metadata.tables["trending_repos"]
    SQLModel.metadata.create_all(bind, tables=[table], checkfirst=True)


def downgrade() -> None:
    op.drop_table("trending_repos")
