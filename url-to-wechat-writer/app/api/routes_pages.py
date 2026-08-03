from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader
from sqlmodel import select, Session, col
from app.api.deps import get_db
from app.config import BASE_DIR
from app.models import GenerationJob, ParsedContent, Source, StyleRule, UserArticle, TitleCandidate
from app.services.style_service import category_label
from app.utils import format_local

router = APIRouter()
_templates = Environment(loader=FileSystemLoader(BASE_DIR / "app" / "templates"), autoescape=True)
_templates.filters["local_time"] = format_local
_templates.filters["category_label"] = category_label


def _render(name: str, **kwargs) -> HTMLResponse:
    tmpl = _templates.get_template(name)
    return HTMLResponse(tmpl.render(**kwargs))


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    return _render("index.html")


@router.get("/jobs", response_class=HTMLResponse)
def jobs_list(request: Request, session: Session = Depends(get_db)):
    jobs = session.exec(
        select(GenerationJob).join(Source).order_by(col(GenerationJob.id).desc()).limit(50)
    ).all()
    return _render("jobs_list.html", jobs=jobs)


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_detail(request: Request, job_id: int, session: Session = Depends(get_db)):
    job = session.get(GenerationJob, job_id)
    if not job:
        return HTMLResponse("<h1>Not Found</h1>", status_code=404)
    source = session.get(Source, job.source_id)
    parsed = session.exec(
        select(ParsedContent)
        .where(ParsedContent.source_id == job.source_id)
        .order_by(col(ParsedContent.id).desc())
    ).first()
    titles = session.exec(
        select(TitleCandidate).where(TitleCandidate.job_id == job_id).order_by(col(TitleCandidate.score).desc())
    ).all()
    return _render("job_detail.html", job=job, source=source, parsed=parsed, titles=titles, request=request)


@router.get("/articles", response_class=HTMLResponse)
def articles(request: Request, session: Session = Depends(get_db)):
    articles = session.exec(
        select(UserArticle).order_by(col(UserArticle.id).desc()).limit(100)
    ).all()
    return _render("articles.html", articles=articles)


@router.get("/settings", response_class=HTMLResponse)
def settings(request: Request, session: Session = Depends(get_db)):
    rules = session.exec(select(StyleRule).order_by(col(StyleRule.id).desc())).all()
    return _render("settings.html", rules=rules)
