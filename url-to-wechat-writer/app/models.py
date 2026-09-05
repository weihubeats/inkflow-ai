from datetime import datetime
from app.utils import utcnow
from typing import Any, Optional
from sqlmodel import SQLModel, Field, Column, JSON
from enum import Enum


class SourceType(str, Enum):
    blog = "blog"
    github = "github"
    twitter = "twitter"
    unknown = "unknown"


class FetchStatus(str, Enum):
    pending = "pending"
    fetched = "fetched"
    manual_required = "manual_required"
    failed = "failed"


class JobStatus(str, Enum):
    queued = "queued"
    processing = "processing"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


class VersionType(str, Enum):
    generated = "generated"
    rewrite = "rewrite"
    final = "final"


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


class ParsedContent(SQLModel, table=True):
    __tablename__ = "parsed_contents"
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="sources.id")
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


class UserArticle(SQLModel, table=True):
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


class GenerationJob(SQLModel, table=True):
    __tablename__ = "generation_jobs"
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(foreign_key="sources.id")
    status: str = Field(default=JobStatus.queued.value)
    priority: int = Field(default=0, index=True)
    generation_mode: str = Field(default="creative")  # "creative" 创作 / "faithful" 忠实译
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
    exported_file_path: Optional[str] = Field(default=None)
    error_message: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class TitleCandidate(SQLModel, table=True):
    __tablename__ = "title_candidates"
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="generation_jobs.id")
    text: str
    style: Optional[str] = Field(default=None)
    score: float = Field(default=0.0)
    selected: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow)


class GenerationVersion(SQLModel, table=True):
    __tablename__ = "generation_versions"
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="generation_jobs.id")
    version_type: str = Field(default=VersionType.generated.value)
    title: Optional[str] = Field(default=None)
    content: str
    diff_summary: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


class Feedback(SQLModel, table=True):
    __tablename__ = "feedbacks"
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="generation_jobs.id")
    rating: int
    comment: Optional[str] = Field(default=None)
    final_title_id: Optional[int] = Field(default=None)
    final_content: Optional[str] = Field(default=None)
    diff_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    metrics_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class StyleRule(SQLModel, table=True):
    __tablename__ = "style_rules"
    id: Optional[int] = Field(default=None, primary_key=True)
    rule: str
    weight: float = Field(default=1.0)
    source: str = Field(default="system")
    enabled: bool = Field(default=True)
    category: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


class PromptTemplate(SQLModel, table=True):
    __tablename__ = "prompt_templates"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    version: int = Field(default=1, index=True)
    content: str
    active: bool = Field(default=False)
    score: float = Field(default=0.0)
    category: Optional[str] = Field(default=None)
    source_type: Optional[str] = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=utcnow)


class EvolutionRun(SQLModel, table=True):
    __tablename__ = "evolution_runs"
    id: Optional[int] = Field(default=None, primary_key=True)
    summary: Optional[str] = Field(default=None)
    rules_added_json: list = Field(default_factory=list, sa_column=Column(JSON))
    feedback_count: int = Field(default=0)
    eval_score: Optional[float] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


class AppSetting(SQLModel, table=True):
    """运行时可编辑的应用配置（key-value），如 AI 模型的 token / 模型名。
    保存后立即生效，无需重启；未保存的键回退到 .env 中的默认值。"""
    __tablename__ = "app_settings"
    key: str = Field(primary_key=True)
    value: str = Field(default="")
    updated_at: datetime = Field(default_factory=utcnow)


class TrendingRepo(SQLModel, table=True):
    __tablename__ = "trending_repos"
    id: Optional[int] = Field(default=None, primary_key=True)
    date: str = Field(index=True)  # YYYY-MM-DD
    rank: int = Field(default=0)
    owner: str
    repo: str
    url: str
    language: Optional[str] = Field(default=None)
    stars: Optional[int] = Field(default=None)
    stars_today: Optional[int] = Field(default=None)
    forks: Optional[int] = Field(default=None)
    github_description: Optional[str] = Field(default=None)
    ai_summary: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
