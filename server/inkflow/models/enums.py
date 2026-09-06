"""SQLModel 实体枚举。"""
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
