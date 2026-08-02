from fastapi import APIRouter, Depends, Request
from sqlmodel import Session, select, col
from app.api.deps import get_db
from app.models import EvolutionRun
from app.services.evolution_service import run_evolution
from app.utils import to_iso

router = APIRouter()


@router.post("/evolution/run")
def run_evolution_endpoint(request: Request):
    data = request.query_params
    limit = int(data.get("limit", 30))
    result = run_evolution(feedback_limit=limit)
    return result


@router.get("/api/evolution")
def list_evolution_runs(session: Session = Depends(get_db)):
    runs = session.exec(
        select(EvolutionRun).order_by(col(EvolutionRun.id).desc()).limit(20)
    ).all()
    result = [
        {"id": int(r.id), "summary": str(r.summary) if r.summary else None,
         "rules_count": len(r.rules_added_json), "created_at": to_iso(r.created_at)}
        for r in runs
    ]
    return result
