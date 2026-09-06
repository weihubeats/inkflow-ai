"""SQLModel 实体。

与 v1 的表结构保持兼容（只移除了随功能砍掉的 ``prompt_templates`` 和
``trending_repos`` 两张表），存量数据库可直接升级。补充了表间
``Relationship``，序列化时可以直接 ``job.source`` 取数据。
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Column, JSON
from sqlmodel import Field, Relationship, SQLModel

from inkflow.core.utils import utcnow
from inkflow.models.enums import FetchStatus, JobStatus, SourceType, VersionType


class Source(SQLModel, table=True):
    __tablename__ = "sources"

    id: Optional[int] = Field(default=None, primary_key=True)
    url: str = Field(index=True)
    url_hash: str = Field(unique=True, index=True)
    source_type: str = Field(default=SourceType.unknown.value)
    fetch_status: str = Field(default=FetchStatus.pending.value)
    raw_html: Optional[str] = Field(default=None)
    raw_text: Optional[str] = Field(default=None)
    metadata_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    jobs: list["GenerationJob"] = Relationship(back_populates="source")
    parsed_contents: list["ParsedContent"] = Relationship(back_populates="source")


class ParsedContent(SQLModel, table=True):
    __tablename__ = "parsed_contents"

    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="sources.id", index=True)
    title: str
    author: Optional[str] = Field(default=None)
    language: str = Field(default="unknown")
    plain_text: str
    markdown_text: str
    images_json: list = Field(default_factory=list, sa_column=Column(JSON))
    code_blocks_json: list = Field(default_factory=list, sa_column=Column(JSON))
    key_points_json: list = Field(default_factory=list, sa_column=Column(JSON))
    extra_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)

    source: Source = Relationship(back_populates="parsed_contents")


class UserArticle(SQLModel, table=True):
    """导入的风格语料库文章。"""

    __tablename__ = "user_articles"

    id: Optional[int] = Field(default=None, primary_key=True)
    title: str
    file_path: Optional[str] = Field(default=None)
    content: str
    summary: Optional[str] = Field(default=None)
    category: Optional[str] = Field(default=None)
    tags_json: list = Field(default_factory=list, sa_column=Column(JSON))
    style_features_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    score: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=utcnow)


class ImageAsset(SQLModel, table=True):
    """图片库素材：用户上传的图片，选文章时可选为封面或插入正文。"""

    __tablename__ = "image_assets"

    id: Optional[int] = Field(default=None, primary_key=True)
    filename: str
    web_path: str = Field(index=True)  # 形如 /images/library/<file>
    file_path: str  # 磁盘绝对路径
    size_bytes: int = Field(default=0)
    mime_type: Optional[str] = Field(default=None)
    tags_json: list = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class AiMedia(SQLModel, table=True):
    """AI 媒体库：AI 生图/生视频的提示词 + 效果图/视频。"""

    __tablename__ = "ai_media"

    id: Optional[int] = Field(default=None, primary_key=True)
    kind: str = Field(default="image", index=True)  # image | video
    filename: str
    web_path: str = Field(index=True)  # 形如 /images/ai_media/<file>
    file_path: str  # 磁盘绝对路径
    size_bytes: int = Field(default=0)
    mime_type: Optional[str] = Field(default=None)
    prompt: str = Field(default="")  # 生成用的提示词
    model: Optional[str] = Field(default=None)  # 生成模型（如 flux/sora/midjourney，可空）
    source_id: Optional[int] = Field(default=None, foreign_key="ai_media.id", index=True)  # 图生视频：源图片记录
    created_at: datetime = Field(default_factory=utcnow)


class GenerationJob(SQLModel, table=True):
    __tablename__ = "generation_jobs"

    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="sources.id", index=True)
    status: str = Field(default=JobStatus.queued.value, index=True)
    priority: int = Field(default=0, index=True)
    generation_mode: str = Field(default="creative")  # creative 创作 / faithful 忠实译
    user_requirements: Optional[str] = Field(default=None)
    source_text_override: Optional[str] = Field(default=None)
    angle: Optional[str] = Field(default=None)
    understand_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    outline_json: list = Field(default_factory=list, sa_column=Column(JSON))
    sections_json: list = Field(default_factory=list, sa_column=Column(JSON))
    article_markdown: Optional[str] = Field(default=None)
    article_html: Optional[str] = Field(default=None)
    summary: Optional[str] = Field(default=None)
    selected_title_id: Optional[int] = Field(default=None)
    final_content: Optional[str] = Field(default=None)
    rating: Optional[int] = Field(default=None)
    feedback_comment: Optional[str] = Field(default=None)
    prompt_template_name: str = Field(default="default")
    prompt_template_version: int = Field(default=1)
    prompts_used_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    progress_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    images_json: list = Field(default_factory=list, sa_column=Column(JSON))
    cover_image: Optional[str] = Field(default=None)  # 图片库图片的 web_path，用作文章封面
    exported_file_path: Optional[str] = Field(default=None)
    error_message: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    source: Source = Relationship(back_populates="jobs")
    titles: list["TitleCandidate"] = Relationship(back_populates="job")
    versions: list["GenerationVersion"] = Relationship(back_populates="job")
    feedbacks: list["Feedback"] = Relationship(back_populates="job")


class TitleCandidate(SQLModel, table=True):
    __tablename__ = "title_candidates"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="generation_jobs.id", index=True)
    text: str
    style: Optional[str] = Field(default=None)
    score: float = Field(default=0.0)
    selected: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow)

    job: GenerationJob = Relationship(back_populates="titles")


class GenerationVersion(SQLModel, table=True):
    __tablename__ = "generation_versions"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="generation_jobs.id", index=True)
    version_type: str = Field(default=VersionType.generated.value)
    title: Optional[str] = Field(default=None)
    content: str
    diff_summary: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)

    job: GenerationJob = Relationship(back_populates="versions")


class Feedback(SQLModel, table=True):
    __tablename__ = "feedbacks"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="generation_jobs.id", index=True)
    rating: int
    comment: Optional[str] = Field(default=None)
    final_title_id: Optional[int] = Field(default=None)
    final_content: Optional[str] = Field(default=None)
    diff_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    metrics_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)

    job: GenerationJob = Relationship(back_populates="feedbacks")


class StyleRule(SQLModel, table=True):
    __tablename__ = "style_rules"

    id: Optional[int] = Field(default=None, primary_key=True)
    rule: str
    weight: float = Field(default=1.0)
    source: str = Field(default="system")  # system | evolution | article_import | manual
    enabled: bool = Field(default=True)
    category: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


class EvolutionRun(SQLModel, table=True):
    """一次「从反馈沉淀规则」的运行记录。"""

    __tablename__ = "evolution_runs"

    id: Optional[int] = Field(default=None, primary_key=True)
    summary: Optional[str] = Field(default=None)
    rules_added_json: list = Field(default_factory=list, sa_column=Column(JSON))
    feedback_count: int = Field(default=0)
    eval_score: Optional[float] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


class TrendingItem(SQLModel, table=True):
    """热点榜条目（来源可插拔：GitHub Trending / Hacker News / …，见 trending_sources.json）。"""

    __tablename__ = "trending_items"

    id: Optional[int] = Field(default=None, primary_key=True)
    date: str = Field(index=True)  # YYYY-MM-DD（采集日）
    source_key: str = Field(index=True)  # 对应来源目录里的 key
    rank: int = Field(default=0)
    title: str
    url: str
    description: Optional[str] = Field(default=None)  # 来源自带的描述
    ai_summary: Optional[str] = Field(default=None)  # LLM 生成的中文说明
    extra_json: dict = Field(default_factory=dict, sa_column=Column(JSON))  # 来源特有字段（stars/score/语言等）
    created_at: datetime = Field(default_factory=utcnow)


class AppSetting(SQLModel, table=True):
    """运行时可编辑配置（key-value）。保存后立即生效，无需重启；
    没有覆盖的键回退到 .env 默认值。"""

    __tablename__ = "app_settings"

    key: str = Field(primary_key=True)
    value: str = Field(default="")
    updated_at: datetime = Field(default_factory=utcnow)
