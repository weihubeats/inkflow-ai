"""图片库 API：列表 / 上传 / 地址抓取 / 打标签 / 标签云 / 删除。"""
from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import BaseModel

from inkflow.services import image_library as lib

router = APIRouter()


class FetchImageRequest(BaseModel):
    url: str
    tags: list[str] = []


class SetTagsRequest(BaseModel):
    tags: list[str] = []


@router.get("/images/tags")
def image_tags():
    return lib.list_tags()


@router.get("/images")
def list_images(limit: int = 200, offset: int = 0, tag: list[str] | None = Query(default=None)):
    return lib.list_images(limit=min(max(limit, 1), 500), offset=max(offset, 0), tags=tag)


@router.post("/images/upload")
async def upload_image(file: UploadFile = File(...), tags: str = Form(default="")):
    content = await file.read()
    return lib.save_upload(file.filename or "image.png", content, file.content_type, tags=tags)


@router.post("/images/from-url")
def fetch_image(body: FetchImageRequest):
    return lib.save_from_url(body.url, tags=body.tags)


@router.put("/images/{asset_id}/tags")
def set_image_tags(asset_id: int, body: SetTagsRequest):
    return lib.set_tags(asset_id, body.tags)


@router.delete("/images/{asset_id}")
def delete_image(asset_id: int):
    lib.delete_image(asset_id)
    return {"ok": True}
