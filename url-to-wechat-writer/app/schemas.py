from datetime import datetime
from typing import Optional
from pydantic import BaseModel, field_validator


class CreateJobRequest(BaseModel):
    url: str
    user_requirements: Optional[str] = None
    source_text_override: Optional[str] = None


class JobResponse(BaseModel):
    id: int
    status: str
    url: Optional[str] = None
    created_at: datetime
    error_message: Optional[str] = None


class SelectTitleRequest(BaseModel):
    title_id: int


class RewriteSectionRequest(BaseModel):
    section_id: str
    instruction: str


class SaveFinalRequest(BaseModel):
    final_content: str
    selected_title_id: Optional[int] = None


class FeedbackRequest(BaseModel):
    rating: int
    comment: Optional[str] = None
    final_content: Optional[str] = None
    selected_title_id: Optional[int] = None

    @field_validator("rating")
    @classmethod
    def rating_range(cls, v: int) -> int:
        if v < 1 or v > 10:
            raise ValueError("rating must be between 1 and 10")
        return v


class ImportArticlesRequest(BaseModel):
    directory_path: str


class StyleRuleRequest(BaseModel):
    rule: str
    weight: float = 1.0
    source: str = "manual"
