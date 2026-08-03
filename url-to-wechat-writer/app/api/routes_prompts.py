from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session, col, select

from app.api.deps import get_db
from app.config import BASE_DIR
from app.models import PromptTemplate
from app.services.style_service import (
    CATEGORY_LABELS,
    SOURCE_TYPE_LABELS,
    category_label,
    source_type_label,
)

router = APIRouter()

PROMPTS_DIR = BASE_DIR / "app" / "prompts"
PROMPT_NAMES = ["understand", "outline", "article", "section", "titles", "rewrite", "style_rules", "classify", "style_import"]


def _to_dict(t: PromptTemplate) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "version": t.version,
        "content": t.content,
        "active": t.active,
        "score": t.score,
        "category": t.category,
        "source_type": t.source_type,
        "created_at": t.created_at.isoformat(),
    }


@router.get("/api/prompts")
def list_prompts(session: Session = Depends(get_db)):
    templates = session.exec(select(PromptTemplate).order_by(col(PromptTemplate.name), col(PromptTemplate.version))).all()
    return [_to_dict(t) for t in templates]


@router.get("/api/prompts/files")
def list_default_files():
    """Default .j2 file contents, for reference/restore."""
    result = {}
    for name in PROMPT_NAMES:
        file_path = PROMPTS_DIR / f"{name}.j2"
        result[name] = file_path.read_text(encoding="utf-8") if file_path.exists() else None
    return result


@router.post("/api/prompts")
def create_prompt(name: str = Form(...), content: str = Form(...), category: str = Form(""), source_type: str = Form(""), session: Session = Depends(get_db)):
    name = name.strip()
    content = content.strip()
    category = category.strip() or None
    source_type = source_type.strip() or None
    if not name or not content:
        return JSONResponse({"ok": False, "error": "名称和内容不能为空"}, status_code=400)
    others = session.exec(
        select(PromptTemplate).where(PromptTemplate.name == name)
    ).all()
    same_dim = [t for t in others if (t.category or None) == category and (t.source_type or None) == source_type]
    version = max((t.version for t in same_dim), default=0) + 1
    t = PromptTemplate(name=name, version=version, content=content, active=False, category=category, source_type=source_type)
    session.add(t)
    session.commit()
    session.refresh(t)
    return _to_dict(t)


@router.post("/api/prompts/{prompt_id}/edit")
def edit_prompt(prompt_id: int, content: str = Form(...), session: Session = Depends(get_db)):
    content = content.strip()
    if not content:
        return JSONResponse({"ok": False, "error": "内容不能为空"}, status_code=400)
    t = session.get(PromptTemplate, prompt_id)
    if not t:
        return JSONResponse({"ok": False, "error": "模板不存在"}, status_code=404)
    t.content = content
    session.add(t)
    session.commit()
    session.refresh(t)
    return _to_dict(t)


@router.post("/api/prompts/{prompt_id}/activate")
def activate_prompt(prompt_id: int, session: Session = Depends(get_db)):
    t = session.get(PromptTemplate, prompt_id)
    if not t:
        return JSONResponse({"ok": False, "error": "模板不存在"}, status_code=404)
    # Only deactivate templates of the same name, category AND source_type
    for other in session.exec(select(PromptTemplate).where(PromptTemplate.name == t.name)).all():
        if (other.category or None) == (t.category or None) and (other.source_type or None) == (t.source_type or None):
            other.active = False
            session.add(other)
    t.active = True
    session.add(t)
    session.commit()
    return {"ok": True, "id": t.id, "name": t.name, "category": t.category, "source_type": t.source_type, "active": True}


@router.post("/api/prompts/{prompt_id}/delete")
def delete_prompt(prompt_id: int, session: Session = Depends(get_db)):
    t = session.get(PromptTemplate, prompt_id)
    if not t:
        return JSONResponse({"ok": False, "error": "模板不存在"}, status_code=404)
    if t.active:
        return JSONResponse({"ok": False, "error": "请先停用/切换后再删除"}, status_code=400)
    session.delete(t)
    session.commit()
    return {"ok": True, "id": prompt_id}


@router.get("/settings/prompts")
def prompts_page(request: Request, session: Session = Depends(get_db)):
    from fastapi.responses import HTMLResponse
    from jinja2 import Environment, FileSystemLoader
    from app.utils import format_local

    templates_env = Environment(loader=FileSystemLoader(BASE_DIR / "app" / "templates"))
    templates_env.filters["local_time"] = format_local
    templates = session.exec(select(PromptTemplate).order_by(col(PromptTemplate.name), col(PromptTemplate.version))).all()

    # Group by name -> source_type -> category -> [versions]
    grouped: dict[str, dict[str, dict[str, list[PromptTemplate]]]] = {}
    for t in templates:
        st_key = t.source_type or ""
        cat_key = t.category or ""
        grouped.setdefault(t.name, {}).setdefault(st_key, {}).setdefault(cat_key, []).append(t)
    html = templates_env.get_template("prompts.html").render(
        grouped=grouped, category_label=category_label, category_labels=CATEGORY_LABELS,
        source_type_label=source_type_label, source_type_labels=SOURCE_TYPE_LABELS,
    )
    return HTMLResponse(html)
