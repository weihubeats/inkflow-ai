from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, col, select

from app.api.deps import get_db
from app.models import StyleRule

router = APIRouter()


@router.get("/api/style-rules")
def list_style_rules(session: Session = Depends(get_db)):
    rules = session.exec(select(StyleRule).order_by(col(StyleRule.id).desc())).all()
    return [{"id": r.id, "rule": r.rule, "weight": r.weight, "source": r.source, "enabled": r.enabled, "category": r.category} for r in rules]


@router.post("/settings/style-rules")
async def add_style_rule(request: Request, session: Session = Depends(get_db)):
    # 兼容 body 表单和 query string 两种传参方式
    form = await request.form()
    params = {k: v for k, v in form.items()}
    for k, v in request.query_params.items():
        params.setdefault(k, v)
    rule = str(params.get("rule", "")).strip()
    if not rule:
        return RedirectResponse(url="/settings")
    try:
        weight = float(params.get("weight", 1.0))
    except ValueError:
        weight = 1.0
    category = str(params.get("category", "")).strip() or None
    sr = StyleRule(rule=rule, weight=weight, source="manual", category=category)
    session.add(sr)
    session.commit()
    return RedirectResponse(url="/settings")


@router.post("/settings/style-rules/{rule_id}/toggle")
def toggle_style_rule(rule_id: int, session: Session = Depends(get_db)):
    sr = session.get(StyleRule, rule_id)
    if sr:
        sr.enabled = not sr.enabled
        session.add(sr)
        session.commit()
    return {"id": rule_id, "enabled": sr.enabled if sr else None}
