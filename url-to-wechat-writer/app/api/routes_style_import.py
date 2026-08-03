from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from app.config import BASE_DIR
from app.services.style_import_service import (
    analyze_urls,
    apply_proposal,
    prompt_updates_for_category,
)

router = APIRouter()


@router.get("/settings/style-import", response_class=HTMLResponse)
def style_import_page(request: Request):
    from jinja2 import Environment, FileSystemLoader

    env = Environment(loader=FileSystemLoader(BASE_DIR / "app" / "templates"))
    html = env.get_template("style_import.html").render()
    return HTMLResponse(html)


@router.post("/api/style-import/analyze")
async def analyze_endpoint(request: Request):
    try:
        data = await request.json()
    except Exception:
        data = {}
    urls = [u.strip() for u in (data.get("urls") or []) if u and u.strip()]
    try:
        return analyze_urls(urls)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"分析失败：{e}"}, status_code=500)


@router.post("/api/style-import/prompt-updates")
async def prompt_updates_endpoint(request: Request):
    try:
        data = await request.json()
    except Exception:
        data = {}
    rules = data.get("style_rules") or []
    category = data.get("category") or ""
    if category not in ("", "github_repo", "tech_share", "practical_tips", "security", "hot_news"):
        return JSONResponse({"ok": False, "error": f"未知的分类：{category}"}, status_code=400)
    try:
        return prompt_updates_for_category(rules, category or None)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"生成失败：{e}"}, status_code=500)


@router.post("/api/style-import/apply")
async def apply_endpoint(request: Request):
    try:
        proposal = await request.json()
    except Exception:
        proposal = {}
    if not proposal.get("style_rules") and not proposal.get("prompt_updates"):
        return JSONResponse({"ok": False, "error": "没有可应用的内容"}, status_code=400)
    try:
        return {"ok": True, **apply_proposal(proposal)}
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"应用失败：{e}"}, status_code=500)
