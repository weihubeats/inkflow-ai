"""AI 媒体库 ai_media 表（提示词 + 效果图/视频）。"""
from alembic import op
import sqlalchemy as sa

revision = "0006_ai_media"
down_revision = "0005_image_tags"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = {row[0] for row in bind.execute(sa.text("select name from sqlite_master where type='table'"))}
    if "ai_media" not in tables:
        op.create_table(
            "ai_media",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("kind", sa.String(), nullable=False, server_default="image"),
            sa.Column("filename", sa.String(), nullable=False),
            sa.Column("web_path", sa.String(), nullable=False),
            sa.Column("file_path", sa.String(), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("mime_type", sa.String(), nullable=True),
            sa.Column("prompt", sa.String(), nullable=False, server_default=""),
            sa.Column("model", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_ai_media_kind", "ai_media", ["kind"])
        op.create_index("ix_ai_media_web_path", "ai_media", ["web_path"])


def downgrade() -> None:
    op.drop_table("ai_media")
