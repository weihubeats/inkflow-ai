from sqlmodel import Session

from app.database import get_session


def get_db() -> Session:
    session = get_session()
    try:
        yield session
    finally:
        session.close()