"""风格工场 API：规则 CRUD、语料库、进化、范文提炼。"""
from inkflow.api.schemas import AddRuleRequest, ExtractApplyRequest, ExtractRequest, ImportCorpusRequest, UpdateRuleRequest
from inkflow.core.utils import to_iso
from fastapi import APIRouter

from inkflow.services.style import evolution, extract, rules
from inkflow.services.style.corpus import StyleService

router = APIRouter()


# ---------------------------------------------------------------------------
# 风格规则
# ---------------------------------------------------------------------------

def _rule_dict(r) -> dict:
    return {
        "id": r.id,
        "rule": r.rule,
        "weight": r.weight,
        "source": r.source,
        "enabled": r.enabled,
        "category": r.category,
        "created_at": to_iso(r.created_at),
    }


@router.get("/style/rules")
def list_rules(category: str | None = None, limit: int = 50, offset: int = 0):
    all_rules = rules.list_rules(category=category)
    limit = min(max(limit, 1), 500)
    offset = max(offset, 0)
    return {
        "items": [_rule_dict(r) for r in all_rules[offset:offset + limit]],
        "total": len(all_rules),
    }


@router.post("/style/rules")
def add_rule(body: AddRuleRequest):
    return _rule_dict(rules.add_rule(body.rule, weight=body.weight, category=body.category))


@router.patch("/style/rules/{rule_id}")
def update_rule(rule_id: int, body: UpdateRuleRequest):
    return _rule_dict(rules.update_rule(rule_id, enabled=body.enabled, rule=body.rule, weight=body.weight))


@router.delete("/style/rules/{rule_id}")
def delete_rule(rule_id: int):
    rules.delete_rule(rule_id)
    return {"ok": True}


# ---------------------------------------------------------------------------
# 语料库
# ---------------------------------------------------------------------------

@router.get("/style/corpus")
def list_corpus(category: str | None = None, limit: int = 20, offset: int = 0):
    articles = StyleService().list_articles(category=category)
    limit = min(max(limit, 1), 500)
    offset = max(offset, 0)
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "category": a.category,
                "file_path": a.file_path,
                "created_at": to_iso(a.created_at),
            }
            for a in articles[offset:offset + limit]
        ],
        "total": len(articles),
    }


@router.post("/style/corpus/import")
def import_corpus(body: ImportCorpusRequest):
    count = StyleService().import_articles_from_directory(body.directory)
    return {"imported": count}


@router.post("/style/corpus/reclassify")
def reclassify_corpus():
    return StyleService().reclassify_articles()


# ---------------------------------------------------------------------------
# 进化（反馈 → 新规则）
# ---------------------------------------------------------------------------

@router.get("/style/evolution")
def list_evolution_runs(limit: int = 20, offset: int = 0):
    limit = min(max(limit, 1), 500)
    offset = max(offset, 0)
    return {
        "items": [
            {
                "id": r.id,
                "summary": r.summary,
                "rules_added": r.rules_added_json,
                "feedback_count": r.feedback_count,
                "created_at": to_iso(r.created_at),
            }
            for r in evolution.list_runs(limit=limit, offset=offset)
        ],
        "total": evolution.count_runs(),
    }


@router.post("/style/evolution")
def run_evolution():
    return evolution.run_evolution()


# ---------------------------------------------------------------------------
# 范文提炼
# ---------------------------------------------------------------------------

@router.post("/style/extract")
def extract_proposal(body: ExtractRequest):
    return extract.analyze_urls(body.urls)


@router.post("/style/extract/apply")
def apply_extract(body: ExtractApplyRequest):
    return extract.apply_proposal({"style_rules": body.style_rules, "category": body.category})
