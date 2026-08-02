from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlmodel import Session, col, select

from app.api.deps import get_db
from app.models import UserArticle
from app.services.style_service import StyleService
from app.utils import to_iso

router = APIRouter()


@router.post("/articles/import")
def import_articles(request: Request):
    data = request.query_params
    directory_path = data.get("directory_path", "")
    if not directory_path:
        return RedirectResponse(url="/articles")
    try:
        count = StyleService().import_articles_from_directory(directory_path)
        return RedirectResponse(url=f"/articles?imported={count}")
    except Exception as e:
        return RedirectResponse(url=f"/articles?error={e!s}")


@router.post("/api/articles/reclassify")
def reclassify_articles_api():
    try:
        result = StyleService().reclassify_articles()
        return {"ok": True, **result}
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"重新分类失败：{e}"}, status_code=500)


@router.get("/api/articles")
def list_articles_api(request: Request, session: Session = Depends(get_db)):
    category = request.query_params.get("category", "").strip()
    stmt = select(UserArticle).order_by(col(UserArticle.id).desc()).limit(100)
    if category:
        stmt = stmt.where(UserArticle.category == category)
    articles = session.exec(stmt).all()
    return [
        {
            "id": a.id, "title": a.title, "file_path": a.file_path,
            "category": a.category, "score": a.score, "created_at": to_iso(a.created_at),
        }
        for a in articles
    ]


def get_article_count() -> int:
    from app.database import get_session

    session = get_session()
    try:
        return session.exec(select(UserArticle)).count()
    finally:
        session.close()
