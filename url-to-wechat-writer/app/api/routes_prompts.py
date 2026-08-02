from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session, select, col

from app.api.deps import get_db
from app.models import PromptTemplate
from app.services.style_service import category_label, CATEGORY_LABELS

router = APIRouter()

PROMPTS_DIR = Path("app/prompts")
PROMPT_NAMES = ["understand", "outline", "section", "titles", "rewrite", "style_rules", "classify", "style_import"]


def _to_dict(t: PromptTemplate) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "version": t.version,
        "content": t.content,
        "active": t.active,
        "score": t.score,
        "category": t.category,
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
def create_prompt(name: str = Form(...), content: str = Form(...), category: str = Form(""), session: Session = Depends(get_db)):
    name = name.strip()
    content = content.strip()
    category = category.strip() or None
    if not name or not content:
        return JSONResponse({"ok": False, "error": "名称和内容不能为空"}, status_code=400)
    others = session.exec(
        select(PromptTemplate).where(PromptTemplate.name == name)
    ).all()
    if category:
        same_cat = [t for t in others if (t.category or None) == category]
        version = max((t.version for t in same_cat), default=0) + 1
    else:
        version = max((t.version for t in others), default=0) + 1
    t = PromptTemplate(name=name, version=version, content=content, active=False, category=category)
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
    # Only deactivate templates of the same name AND same category
    for other in session.exec(select(PromptTemplate).where(PromptTemplate.name == t.name)).all():
        if (other.category or None) == (t.category or None):
            other.active = False
            session.add(other)
    t.active = True
    session.add(t)
    session.commit()
    return {"ok": True, "id": t.id, "name": t.name, "category": t.category, "active": True}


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

    templates_env = Environment(loader=FileSystemLoader("app/templates"))
    templates_env.filters["local_time"] = format_local
    templates = session.exec(select(PromptTemplate).order_by(col(PromptTemplate.name), col(PromptTemplate.version))).all()

    # Group by (name, category): name -> category -> [versions]
    grouped: dict[str, dict[str, list[PromptTemplate]]] = {}
    for t in templates:
        cat_key = t.category or ""
        grouped.setdefault(t.name, {}).setdefault(cat_key, []).append(t)
    html = templates_env.get_template("prompts.html").render(
        grouped=grouped, category_label=category_label, category_labels=CATEGORY_LABELS,
    )
    return HTMLResponse(html)
