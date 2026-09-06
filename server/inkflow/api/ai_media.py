"""AI 媒体库 API：列表 / 上传 / 地址抓取 / 改提示词 / 删除。"""
from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel

from inkflow.services import ai_media as lib

router = APIRouter()


class FetchMediaRequest(BaseModel):
    url: str
    prompt: str = ""
    model: str = ""


class UpdateMediaRequest(BaseModel):
    prompt: str | None = None
    model: str | None = None


@router.get("/ai-media")
def list_media(kind: str | None = None, q: str | None = None,
               limit: int = 20, offset: int = 0):
    return lib.list_media(kind=kind, q=q,
                          limit=min(max(limit, 1), 500), offset=max(offset, 0))


@router.post("/ai-media/upload")
async def upload_media(file: UploadFile = File(...),
                       prompt: str = Form(default=""),
                       model: str = Form(default="")):
    content = await file.read()
    return lib.save_upload(file.filename or "media", content, file.content_type,
                           prompt=prompt, model=model)


@router.post("/ai-media/from-url")
def fetch_media(body: FetchMediaRequest):
    return lib.save_from_url(body.url, prompt=body.prompt, model=body.model)


@router.put("/ai-media/{asset_id}")
def update_media(asset_id: int, body: UpdateMediaRequest):
    return lib.update_media(asset_id, prompt=body.prompt, model=body.model)


@router.delete("/ai-media/{asset_id}")
def delete_media(asset_id: int):
    lib.delete_media(asset_id)
    return {"ok": True}
