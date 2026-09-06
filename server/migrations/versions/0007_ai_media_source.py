"""AI 媒体库图生视频关联：ai_media.source_id 自关联到源图片记录。"""
from alembic import op
import sqlalchemy as sa

revision = "0007_ai_media_source"
down_revision = "0006_ai_media"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    cols = {row[1] for row in bind.execute(sa.text("PRAGMA table_info(ai_media)"))}
    if "source_id" not in cols:
        op.add_column("ai_media", sa.Column("source_id", sa.Integer(), nullable=True))
    idx = {row[0] for row in bind.execute(
        sa.text("select name from sqlite_master where type='index' and tbl_name='ai_media'"))}
    if "ix_ai_media_source_id" not in idx:
        op.create_index("ix_ai_media_source_id", "ai_media", ["source_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_media_source_id", table_name="ai_media")
    with op.batch_alter_table("ai_media") as batch_op:
        batch_op.drop_column("source_id")
