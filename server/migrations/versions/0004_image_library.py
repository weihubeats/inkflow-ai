"""图片库 + 文章封面。

* 新建 image_assets 表（用户上传的图片库）
* generation_jobs 新增 cover_image 列（图片库图片的 web_path，用作封面）
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_image_library"
down_revision = "0003_generic_trending_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = {row[0] for row in bind.execute(sa.text("select name from sqlite_master where type='table'"))}
    if "image_assets" not in tables:
        op.create_table(
            "image_assets",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("filename", sa.String(), nullable=False),
            sa.Column("web_path", sa.String(), nullable=False),
            sa.Column("file_path", sa.String(), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("mime_type", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_image_assets_web_path", "image_assets", ["web_path"])

    cols = {row[1] for row in bind.execute(sa.text("PRAGMA table_info(generation_jobs)"))}
    if "cover_image" not in cols:
        op.add_column("generation_jobs", sa.Column("cover_image", sa.String(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    cols = {row[1] for row in bind.execute(sa.text("PRAGMA table_info(generation_jobs)"))}
    if "cover_image" in cols:
        op.drop_column("generation_jobs", "cover_image")
    op.drop_table("image_assets")
