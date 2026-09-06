"""API 请求体 DTO（Pydantic）。响应统一由服务层序列化为 dict。"""
from pydantic import BaseModel, Field


class CreateJobRequest(BaseModel):
    url: str
    user_requirements: str = ""
    source_text_override: str = ""
    generation_mode: str = Field(default="creative", pattern="^(creative|faithful)$")


class RetryJobRequest(BaseModel):
    source_text_override: str = ""


class PriorityRequest(BaseModel):
    priority: int = Field(ge=0, le=100)


class SelectTitleRequest(BaseModel):
    title_id: int


class RewriteSectionRequest(BaseModel):
    section_id: str
    instruction: str


class SaveFinalRequest(BaseModel):
    content: str
    selected_title_id: int | None = None


class SetCoverRequest(BaseModel):
    # 图片库图片的 web_path（/images/library/xxx），传空即清除封面
    web_path: str | None = None


class FeedbackRequest(BaseModel):
    rating: int = Field(ge=1, le=10)
    comment: str = ""
    content: str = ""
    selected_title_id: int | None = None


class ImportCorpusRequest(BaseModel):
    directory: str


class AddRuleRequest(BaseModel):
    rule: str
    weight: float = 1.0
    category: str | None = None


class UpdateRuleRequest(BaseModel):
    enabled: bool | None = None
    rule: str | None = None
    weight: float | None = None


class ExtractRequest(BaseModel):
    urls: list[str]


class ExtractApplyRequest(BaseModel):
    style_rules: list[str] = []
    category: str | None = None


class SaveSettingsRequest(BaseModel):
    config: dict[str, str]


class TestSettingsRequest(BaseModel):
    target: str = Field(pattern="^(llm|embedding)$")
    config: dict[str, str] = {}


class SavePromptRequest(BaseModel):
    content: str
