"""迁移到通用热点条目表 trending_items。

* 把 trending_repos 的存量数据迁过来（source_key='github'，GitHub 特有字段进 extra_json）
* 删除 trending_repos（被 trending_items 取代）
"""
import json

from alembic import op
from sqlalchemy import text
import sqlmodel

revision = "0003_generic_trending_items"
down_revision = "0002_restore_trending_repos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    import inkflow.models  # noqa: F401  注册表结构
    from sqlmodel import SQLModel

    bind = op.get_bind()
    SQLModel.metadata.create_all(bind, tables=[SQLModel.metadata.tables["trending_items"]], checkfirst=True)

    tables = {row[0] for row in bind.execute(text("select name from sqlite_master where type='table'"))}
    if "trending_repos" not in tables:
        return

    rows = bind.execute(text(
        "select date, rank, owner, repo, url, language, stars, stars_today, forks, "
        "github_description, ai_summary, created_at from trending_repos order by date, rank"
    )).mappings().all()
    for r in rows:
        extra = {k: r[k] for k in ("owner", "repo", "language", "stars", "stars_today", "forks") if r[k] is not None}
        bind.execute(
            text("insert into trending_items (date, source_key, rank, title, url, description, ai_summary, extra_json, created_at) "
                 "values (:date, 'github', :rank, :title, :url, :description, :ai_summary, :extra, :created_at)"),
            {
                "date": r["date"], "rank": r["rank"],
                "title": f"{r['owner']}/{r['repo']}", "url": r["url"],
                "description": r["github_description"], "ai_summary": r["ai_summary"],
                "extra": json.dumps(extra, ensure_ascii=False),
                "created_at": r["created_at"],
            },
        )
    op.drop_table("trending_repos")


def downgrade() -> None:
    # 不支持回退（trending_repos 已被通用表取代）
    pass
