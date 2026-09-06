"""图片库图片打标签（筛选封面用）。"""
from alembic import op
import sqlalchemy as sa

revision = "0005_image_tags"
down_revision = "0004_image_library"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    cols = {row[1] for row in bind.execute(sa.text("PRAGMA table_info(image_assets)"))}
    if "tags_json" not in cols:
        op.add_column("image_assets", sa.Column("tags_json", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    bind = op.get_bind()
    cols = {row[1] for row in bind.execute(sa.text("PRAGMA table_info(image_assets)"))}
    if "tags_json" in cols:
        op.drop_column("image_assets", "tags_json")
