from sqlmodel import SQLModel, Session, create_engine
from app.config import settings

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        settings.ensure_paths()
        db_path = settings.DATABASE_URL
        if db_path.startswith("sqlite:///"):
            # Extract path part, resolve to absolute
            path_str = db_path[10:]
            from pathlib import Path
            abs_path = str(Path(path_str).resolve())
            db_path = f"sqlite:///{abs_path}"
        _engine = create_engine(db_path, echo=False, connect_args={"timeout": 10, "check_same_thread": False})
    return _engine


engine = _get_engine()


def init_db() -> None:
    global _engine
    settings.ensure_paths()
    db_path = settings.DATABASE_URL
    if db_path.startswith("sqlite:///"):
        path_str = db_path[10:]
        from pathlib import Path
        abs_path = str(Path(path_str).resolve())
        db_path = f"sqlite:///{abs_path}"
    _engine = create_engine(db_path, echo=False, connect_args={"timeout": 10, "check_same_thread": False})
    SQLModel.metadata.create_all(_engine)
    _migrate(_engine)


def _migrate(engine) -> None:
    """Lightweight additive migrations for SQLite (no alembic in this project)."""
    from sqlalchemy import text

    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(generation_jobs)"))}
        if "priority" not in cols:
            conn.execute(text(
                "ALTER TABLE generation_jobs ADD COLUMN priority INTEGER NOT NULL DEFAULT 0"
            ))

        rule_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(style_rules)"))}
        if "category" not in rule_cols:
            conn.execute(text(
                "ALTER TABLE style_rules ADD COLUMN category VARCHAR"
            ))

        pt_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(prompt_templates)"))}
        if "category" not in pt_cols:
            conn.execute(text(
                "ALTER TABLE prompt_templates ADD COLUMN category VARCHAR"
            ))

        if "source_type" not in pt_cols:
            conn.execute(text(
                "ALTER TABLE prompt_templates ADD COLUMN source_type VARCHAR"
            ))

        job_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(generation_jobs)"))}
        if "prompts_used_json" not in job_cols:
            conn.execute(text(
                "ALTER TABLE generation_jobs ADD COLUMN prompts_used_json JSON"
            ))

        if "progress_json" not in job_cols:
            conn.execute(text(
                "ALTER TABLE generation_jobs ADD COLUMN progress_json JSON"
            ))

        if "generation_mode" not in job_cols:
            conn.execute(text(
                "ALTER TABLE generation_jobs ADD COLUMN generation_mode VARCHAR DEFAULT 'creative'"
            ))

        if "images_json" not in job_cols:
            conn.execute(text(
                "ALTER TABLE generation_jobs ADD COLUMN images_json JSON"
            ))

        job_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(generation_jobs)"))}
        if "exported_file_path" not in job_cols:
            conn.execute(text(
                "ALTER TABLE generation_jobs ADD COLUMN exported_file_path VARCHAR"
            ))


def get_session() -> Session:
    return Session(_get_engine())


def dispose_engine() -> None:
    global _engine, engine
    for e in (_engine, engine):
        if e is not None:
            e.dispose()
    _engine = None
    engine = None
